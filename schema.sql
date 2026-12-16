-- Hospital Bed Occupancy & Resource Monitoring Pipeline
-- SQLite syntax. For MySQL / SQL Server change AUTOINCREMENT -> AUTO_INCREMENT / IDENTITY.

CREATE TABLE IF NOT EXISTS wards (
    ward_id     INTEGER PRIMARY KEY,
    ward_name   TEXT NOT NULL UNIQUE,
    total_beds  INTEGER NOT NULL CHECK (total_beds > 0)
);

CREATE TABLE IF NOT EXISTS admissions (
    admission_id    TEXT PRIMARY KEY,
    patient_ref     TEXT NOT NULL,                 -- anonymous reference, no real identity
    ward_id         INTEGER NOT NULL REFERENCES wards(ward_id),
    admit_date      TEXT NOT NULL,                 -- YYYY-MM-DD
    discharge_date  TEXT,                          -- NULL = still admitted
    CHECK (discharge_date IS NULL OR discharge_date >= admit_date)
);

-- One row per ward per day, built by the ETL from admissions.
CREATE TABLE IF NOT EXISTS daily_occupancy (
    ward_id         INTEGER NOT NULL REFERENCES wards(ward_id),
    occ_date        TEXT NOT NULL,
    occupied_beds   INTEGER NOT NULL,
    total_beds      INTEGER NOT NULL,
    occupancy_rate  REAL NOT NULL,                 -- percent
    PRIMARY KEY (ward_id, occ_date)
);

-- Audit log: what every ETL run read, removed and loaded.
CREATE TABLE IF NOT EXISTS etl_runs (
    run_id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at                  TEXT NOT NULL,
    rows_in                 INTEGER NOT NULL,
    missing_values_removed  INTEGER NOT NULL,
    duplicates_removed      INTEGER NOT NULL,
    invalid_dates_removed   INTEGER NOT NULL,
    bad_date_range_removed  INTEGER NOT NULL,
    unknown_ward_removed    INTEGER NOT NULL,
    rows_loaded             INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_adm_ward      ON admissions (ward_id);
CREATE INDEX IF NOT EXISTS ix_adm_admit     ON admissions (admit_date);
CREATE INDEX IF NOT EXISTS ix_adm_discharge ON admissions (discharge_date);
CREATE INDEX IF NOT EXISTS ix_occ_date      ON daily_occupancy (occ_date);
