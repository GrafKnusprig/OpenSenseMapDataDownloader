#!/usr/bin/env python3
"""Download all sensor data for a senseBox from OpenSenseMap.

Usage:
  python download_sensebox_data.py <box_id> [--from-date ISO] [--to-date ISO]

Dates should be ISO 8601 strings, e.g. 2024-01-01T00:00:00Z
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import time
import urllib.parse
import urllib.request
import urllib.error
from typing import Iterable, List, Dict, Any, Optional, Tuple

API_BASE = "https://api.opensensemap.org"


def _request_json(url: str) -> Any:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} for URL: {url}") from exc
    return json.loads(data)


def _sanitize_filename(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9._-]+", "_", value)
    return value.strip("_") or "sensor"


def _extract_measurements(payload: Any) -> List[Dict[str, Any]]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("measurements", "data", "entries"):
            if key in payload and isinstance(payload[key], list):
                return payload[key]
    return []


def _normalize_iso_input(value: Optional[str], is_start: bool) -> Optional[str]:
    if not value:
        return None
    value = value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return value + ("T00:00:00Z" if is_start else "T23:59:59Z")
    if "T" in value and not re.search(r"Z$|[+-]\d{2}:?\d{2}$", value):
        return value + "Z"
    return value


def _default_date_range(from_date: Optional[str], to_date: Optional[str]) -> Tuple[str, str]:
    if from_date or to_date:
        return (
            _normalize_iso_input(from_date, True),
            _normalize_iso_input(to_date, False),
        )
    now_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return ("1970-01-01T00:00:00Z", now_utc)


def _build_query(from_date: Optional[str], to_date: Optional[str], page: int, limit: int) -> str:
    params = {}
    if from_date:
        params["from-date"] = from_date
    if to_date:
        params["to-date"] = to_date
    if limit > 0:
        params["limit"] = str(limit)
        params["page"] = str(page)
    if not params:
        return ""
    return "?" + urllib.parse.urlencode(params)


def _write_csv_header(writer: csv.writer) -> None:
    writer.writerow([
        "timestamp",
        "value",
        "unit",
        "sensor_id",
        "sensor_title",
        "sensor_type",
        "box_id",
    ])


def _normalize_measurement(m: Dict[str, Any]) -> Tuple[str, Any]:
    timestamp = m.get("createdAt") or m.get("timestamp") or m.get("time") or ""
    value = m.get("value")
    return timestamp, value


def download_box_data(
    box_id: str,
    output_dir: str,
    from_date: Optional[str],
    to_date: Optional[str],
    page_limit: int,
    sleep_seconds: float,
) -> None:
    box_url = f"{API_BASE}/boxes/{urllib.parse.quote(box_id)}"
    box = _request_json(box_url)

    from_date, to_date = _default_date_range(from_date, to_date)

    sensors: List[Dict[str, Any]] = box.get("sensors", []) if isinstance(box, dict) else []
    if not sensors:
        raise RuntimeError("No sensors found for the provided box id.")

    os.makedirs(output_dir, exist_ok=True)

    for sensor in sensors:
        sensor_id = sensor.get("_id") or sensor.get("id")
        if not sensor_id:
            continue
        title = sensor.get("title") or sensor.get("sensorType") or "sensor"
        sensor_type = sensor.get("sensorType") or ""
        unit = sensor.get("unit") or sensor.get("unitName") or ""

        safe_title = _sanitize_filename(title)
        file_name = f"sensor_{sensor_id}_{safe_title}.csv"
        file_path = os.path.join(output_dir, file_name)

        measurements_url = (
            f"{API_BASE}/boxes/{urllib.parse.quote(box_id)}/data/"
            f"{urllib.parse.quote(sensor_id)}"
        )

        page = 1
        total_written = 0
        prev_signature: Optional[Tuple[str, str, int]] = None
        with open(file_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            _write_csv_header(writer)

            while True:
                query = _build_query(from_date, to_date, page, page_limit)
                try:
                    payload = _request_json(measurements_url + query)
                except RuntimeError as exc:
                    print(f"Skipping sensor {sensor_id} ({title}): {exc}")
                    break
                if isinstance(payload, dict) and "code" in payload and "message" in payload:
                    raise RuntimeError(
                        f"API error for dates: {payload.get('code')} - {payload.get('message')}"
                    )
                measurements = _extract_measurements(payload)
                if not measurements:
                    break

                first_ts, _ = _normalize_measurement(measurements[0])
                last_ts, _ = _normalize_measurement(measurements[-1])
                signature = (str(first_ts), str(last_ts), len(measurements))
                if prev_signature == signature:
                    print(
                        f"Pagination not supported for sensor {sensor_id} ({title}); "
                        "stopping to avoid duplicate rows."
                    )
                    break
                prev_signature = signature

                for m in measurements:
                    timestamp, value = _normalize_measurement(m)
                    writer.writerow([
                        timestamp,
                        value,
                        unit,
                        sensor_id,
                        title,
                        sensor_type,
                        box_id,
                    ])
                    total_written += 1

                if page_limit <= 0:
                    break
                if len(measurements) < page_limit:
                    break
                page += 1
                if sleep_seconds > 0:
                    time.sleep(sleep_seconds)

        print(f"Saved {total_written} rows to {file_path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download all OpenSenseMap sensor data for a senseBox to CSV files."
    )
    parser.add_argument("box_id", help="SenseBox ID")
    parser.add_argument(
        "--output-dir",
        default="data",
        help="Directory to write CSV files (default: data)",
    )
    parser.add_argument(
        "--from-date",
        dest="from_date",
        default=None,
        help="Start date (ISO 8601), optional",
    )
    parser.add_argument(
        "--to-date",
        dest="to_date",
        default=None,
        help="End date (ISO 8601), optional",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=1000,
        help="Page size for API requests (default: 1000). Use 0 to disable paging.",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=0.0,
        help="Sleep seconds between pages (default: 0)",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    download_box_data(
        box_id=args.box_id,
        output_dir=args.output_dir,
        from_date=args.from_date,
        to_date=args.to_date,
        page_limit=args.limit,
        sleep_seconds=args.sleep,
    )
