"""ETL pipeline: Extract raw CSV files -> Transform (clean and validate) -> Load into SQL.

Safe to run again and again: each run rebuilds the tables from the raw files.
"""
import os
from datetime import date, datetime

import pandas as pd

from db import get_conn, init_db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RAW_DIR = os.path.join(BASE_DIR, "data", "raw")
REQUIRED = ["admission_id", "patient_ref", "ward_id", "admit_date"]


# ---------------- Extract ----------------
def extract():
    wards = pd.read_csv(os.path.join(RAW_DIR, "wards.csv"))
    admissions = pd.read_csv(os.path.join(RAW_DIR, "admissions_raw.csv"),
                             dtype=str, keep_default_na=False)
    admissions = admissions.apply(lambda col: col.str.strip()).replace("", pd.NA)
    return wards, admissions


# ---------------- Transform ----------------
def transform(admissions, wards):
    """Clean the data. Returns the clean table and a count of rows removed by each check."""
    stats = {"rows_in": len(admissions)}
    df = admissions.copy()

    # 1. missing required values
    missing = df[REQUIRED].isna().any(axis=1)
    stats["missing_values_removed"] = int(missing.sum())
    df = df[~missing]

    # 2. duplicate admissions (keep the first one)
    before = len(df)
    df = df.drop_duplicates(subset="admission_id", keep="first")
    stats["duplicates_removed"] = before - len(df)

    # 3. invalid dates (text that is not a real YYYY-MM-DD date)
    admit = pd.to_datetime(df["admit_date"], format="%Y-%m-%d", errors="coerce")
    discharge = pd.to_datetime(df["discharge_date"], format="%Y-%m-%d", errors="coerce")
    invalid = admit.isna() | (df["discharge_date"].notna() & discharge.isna())
    stats["invalid_dates_removed"] = int(invalid.sum())
    df = df.assign(admit_date=admit, discharge_date=discharge)[~invalid]

    # 4. discharge before admission
    bad_range = df["discharge_date"] < df["admit_date"]
    stats["bad_date_range_removed"] = int(bad_range.sum())
    df = df[~bad_range]

    # 5. ward that is not in the wards table
    df = df.assign(ward_id=pd.to_numeric(df["ward_id"], errors="coerce"))
    unknown = ~df["ward_id"].isin(wards["ward_id"])
    stats["unknown_ward_removed"] = int(unknown.sum())
    df = df[~unknown].copy()
    df["ward_id"] = df["ward_id"].astype(int)

    stats["rows_loaded"] = len(df)
    return df.reset_index(drop=True), stats


def build_daily_occupancy(clean, wards):
    """For every ward and day: how many beds were occupied? (+1 on admit day, -1 on discharge day)."""
    days = pd.date_range(clean["admit_date"].min(), pd.Timestamp(date.today()))
    frames = []
    for ward in wards.itertuples():
        w = clean[clean["ward_id"] == ward.ward_id]
        arrivals = w["admit_date"].value_counts().reindex(days, fill_value=0)
        leaving = w["discharge_date"].dropna().value_counts().reindex(days, fill_value=0)
        occupied = (arrivals - leaving).cumsum()
        frames.append(pd.DataFrame({
            "ward_id": ward.ward_id,
            "occ_date": days.strftime("%Y-%m-%d"),
            "occupied_beds": occupied.values.astype(int),
            "total_beds": ward.total_beds,
            "occupancy_rate": (100.0 * occupied.values / ward.total_beds).round(1),
        }))
    return pd.concat(frames, ignore_index=True)


# ---------------- Load ----------------
def to_records(frame):
    """DataFrame -> list of tuples with plain Python values (None for missing)."""
    return [tuple(None if pd.isna(v) else (v.item() if hasattr(v, "item") else v) for v in row)
            for row in frame.itertuples(index=False, name=None)]


def load(clean, wards, occupancy, stats):
    admissions = clean.copy()
    admissions["admit_date"] = admissions["admit_date"].dt.strftime("%Y-%m-%d")
    admissions["discharge_date"] = admissions["discharge_date"].dt.strftime("%Y-%m-%d")

    with get_conn() as conn:
        # delete children first because of the foreign keys
        conn.execute("DELETE FROM daily_occupancy")
        conn.execute("DELETE FROM admissions")
        conn.execute("DELETE FROM wards")
        conn.executemany("INSERT INTO wards (ward_id, ward_name, total_beds) VALUES (?, ?, ?)",
                         to_records(wards[["ward_id", "ward_name", "total_beds"]]))
        conn.executemany(
            "INSERT INTO admissions (admission_id, patient_ref, ward_id, admit_date, discharge_date) "
            "VALUES (?, ?, ?, ?, ?)",
            to_records(admissions[["admission_id", "patient_ref", "ward_id", "admit_date", "discharge_date"]]))
        conn.executemany(
            "INSERT INTO daily_occupancy (ward_id, occ_date, occupied_beds, total_beds, occupancy_rate) "
            "VALUES (?, ?, ?, ?, ?)",
            to_records(occupancy[["ward_id", "occ_date", "occupied_beds", "total_beds", "occupancy_rate"]]))
        conn.execute(
            "INSERT INTO etl_runs (run_at, rows_in, missing_values_removed, duplicates_removed, "
            "invalid_dates_removed, bad_date_range_removed, unknown_ward_removed, rows_loaded) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), stats["rows_in"],
             stats["missing_values_removed"], stats["duplicates_removed"],
             stats["invalid_dates_removed"], stats["bad_date_range_removed"],
             stats["unknown_ward_removed"], stats["rows_loaded"]))


def main():
    init_db()
    wards, raw = extract()
    clean, stats = transform(raw, wards)
    occupancy = build_daily_occupancy(clean, wards)
    load(clean, wards, occupancy, stats)

    print("ETL finished")
    print(f"  rows read            : {stats['rows_in']}")
    print(f"  missing values       : -{stats['missing_values_removed']}")
    print(f"  duplicates           : -{stats['duplicates_removed']}")
    print(f"  invalid dates        : -{stats['invalid_dates_removed']}")
    print(f"  discharge < admit    : -{stats['bad_date_range_removed']}")
    print(f"  unknown ward         : -{stats['unknown_ward_removed']}")
    print(f"  rows loaded          : {stats['rows_loaded']}")
    print(f"  daily occupancy rows : {len(occupancy)}")


if __name__ == "__main__":
    main()
