# OpenSenseMap Data Downloader

## Usage

Download all sensor data for a senseBox into per-sensor CSV files:

- python download_sensebox_data.py <box_id>

Optional date range (ISO 8601):

- python download_sensebox_data.py <box_id> --from-date 2025-04-01 --to-date 2025-10-31

Outputs are written to the data/ directory by default. Use --output-dir to change it.
