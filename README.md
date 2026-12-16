# Hospital Bed Occupancy & Resource Monitoring Pipeline

Hospitals need to know every day which wards are nearly full and how long patients stay.
This project is a small **data pipeline** that turns raw daily admission files into
trusted bed-occupancy numbers, exposes them through a **Flask API** and shows them in a
**Streamlit dashboard** with automatic low-availability alerts.

> All data is synthetic. No real patient information (PHI) is used.

## How it works
```
raw CSV files  ->  ETL (Python + Pandas)  ->  SQL database  ->  Flask API  ->  Streamlit dashboard
```
1. **Extract:** read `wards.csv` and `admissions_raw.csv`.
2. **Transform:** remove missing values, duplicates, invalid dates, discharge-before-admission rows
   and unknown wards. Every check is counted.
3. **Load:** write clean tables to SQL, build a `daily_occupancy` table, and log the run in `etl_runs`.
4. **Serve:** SQL analytics (window functions, CTEs) behind REST endpoints.
5. **Visualise:** occupancy alerts, trends, patient flow, length of stay and a data-quality page.

## Key metrics
- **Bed occupancy rate** = occupied beds / total beds x 100 (Normal < 85%, High >= 85%, Critical >= 95%)
- **Average length of stay (ALOS)** = total days stayed / patients discharged

## Project structure
| File | Purpose |
|------|---------|
| `generate_data.py` | Creates synthetic raw CSV files, with deliberate data-quality problems |
| `etl.py` | Extract, transform and load pipeline with data-quality checks |
| `schema.sql` | Tables, constraints and indexes |
| `db.py` | Database connection helper |
| `app.py` | Flask REST API |
| `dashboard.py` | Streamlit dashboard |

## Run locally
```bash
python -m venv venv
venv\Scripts\activate          # Windows  (Mac/Linux: source venv/bin/activate)
pip install -r requirements.txt

python generate_data.py        # create the raw CSV files
python etl.py                  # clean and load into the database
python app.py                  # terminal 1: API on http://127.0.0.1:5001
streamlit run dashboard.py     # terminal 2: dashboard on http://localhost:8501
```
Running `etl.py` again rebuilds the tables, so it is safe to repeat.

## API endpoints
| Endpoint | Description |
|----------|-------------|
| `/occupancy/current` | Latest occupancy per ward with Normal / High / Critical status |
| `/occupancy/trend` | Daily occupancy per ward |
| `/occupancy/hospital-trend` | Hospital-wide occupancy with 7-day moving average (`AVG() OVER`) |
| `/los/by-ward` | Average and maximum length of stay per ward |
| `/los/distribution` | Patients grouped into length-of-stay bands |
| `/flow/daily` | Admissions and discharges per day |
| `/etl/last-run` | What the last ETL run read, rejected and loaded |

Optional filters on most endpoints: `?ward_id=2&start_date=2026-10-01&end_date=2026-12-15`

## Tech stack
Python · Pandas · SQL (SQLite, portable to MySQL / SQL Server) · Flask · Streamlit · Plotly

## Possible next steps
- Schedule the ETL daily (cron, Airflow or a Fabric pipeline)
- Move to MySQL or SQL Server with SQLAlchemy
- Add pytest tests for the transform checks
- Forecast next-week occupancy
