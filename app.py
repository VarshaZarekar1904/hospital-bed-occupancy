"""Flask REST API for hospital bed occupancy and length-of-stay analytics."""
from flask import Flask, jsonify, request

from db import get_conn, init_db

app = Flask(__name__)
init_db()


# ---------- helpers ----------
def query(sql, params=()):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def build_where(date_col, ward_col=None, extra=None):
    """WHERE clause from the optional filters ?start_date=&end_date=&ward_id="""
    clauses, params = list(extra or []), []
    if request.args.get("start_date"):
        clauses.append(f"{date_col} >= ?")
        params.append(request.args["start_date"])
    if request.args.get("end_date"):
        clauses.append(f"{date_col} <= ?")
        params.append(request.args["end_date"])
    if ward_col and request.args.get("ward_id"):
        clauses.append(f"{ward_col} = ?")
        params.append(request.args["ward_id"])
    return ("WHERE " + " AND ".join(clauses)) if clauses else "", params


# ---------- basic ----------
@app.get("/health")
def health():
    return jsonify(status="ok")


@app.get("/meta")
def meta():
    rows = query("SELECT MIN(occ_date) AS min_date, MAX(occ_date) AS max_date FROM daily_occupancy")
    return jsonify(rows[0])


@app.get("/wards")
def wards():
    return jsonify(query("SELECT ward_id, ward_name, total_beds FROM wards ORDER BY ward_name"))


@app.get("/etl/last-run")
def last_run():
    rows = query("SELECT * FROM etl_runs ORDER BY run_id DESC LIMIT 1")
    return jsonify(rows[0] if rows else {})


# ---------- occupancy ----------
@app.get("/occupancy/current")
def occupancy_current():
    """Latest day in the data, one row per ward, with an alert status."""
    sql = """
        SELECT w.ward_id, w.ward_name AS ward, o.occ_date AS as_of, w.total_beds,
               o.occupied_beds, w.total_beds - o.occupied_beds AS available_beds,
               o.occupancy_rate,
               CASE WHEN o.occupancy_rate >= 95 THEN 'Critical'
                    WHEN o.occupancy_rate >= 85 THEN 'High'
                    ELSE 'Normal' END AS status
        FROM daily_occupancy o
        JOIN wards w ON w.ward_id = o.ward_id
        WHERE o.occ_date = (SELECT MAX(occ_date) FROM daily_occupancy)
        ORDER BY o.occupancy_rate DESC"""
    return jsonify(query(sql))


@app.get("/occupancy/trend")
def occupancy_trend():
    where, params = build_where("o.occ_date", "o.ward_id")
    sql = f"""
        SELECT o.occ_date AS date, w.ward_name AS ward, o.occupied_beds,
               o.total_beds, o.occupancy_rate
        FROM daily_occupancy o
        JOIN wards w ON w.ward_id = o.ward_id
        {where}
        ORDER BY o.occ_date, w.ward_name"""
    return jsonify(query(sql, params))


@app.get("/occupancy/hospital-trend")
def hospital_trend():
    """Hospital-wide daily occupancy with a 7-day moving average (window function)."""
    where, params = build_where("o.occ_date", "o.ward_id")
    sql = f"""
        WITH daily AS (
            SELECT o.occ_date AS date,
                   SUM(o.occupied_beds) AS occupied,
                   SUM(o.total_beds)    AS total,
                   ROUND(100.0 * SUM(o.occupied_beds) / SUM(o.total_beds), 1) AS occupancy_rate
            FROM daily_occupancy o
            {where}
            GROUP BY o.occ_date
        )
        SELECT *,
               ROUND(AVG(occupancy_rate) OVER (ORDER BY date
                     ROWS BETWEEN 6 PRECEDING AND CURRENT ROW), 1) AS avg_7day
        FROM daily
        ORDER BY date"""
    return jsonify(query(sql, params))


# ---------- length of stay ----------
@app.get("/los/by-ward")
def los_by_ward():
    """Average length of stay for patients discharged in the selected period."""
    where, params = build_where("a.discharge_date", "a.ward_id", ["a.discharge_date IS NOT NULL"])
    sql = f"""
        SELECT w.ward_name AS ward,
               COUNT(*) AS discharges,
               ROUND(AVG(julianday(a.discharge_date) - julianday(a.admit_date)), 1) AS avg_los_days,
               CAST(MAX(julianday(a.discharge_date) - julianday(a.admit_date)) AS INTEGER) AS max_los_days
        FROM admissions a
        JOIN wards w ON w.ward_id = a.ward_id
        {where}
        GROUP BY w.ward_id
        ORDER BY avg_los_days DESC"""
    return jsonify(query(sql, params))


@app.get("/los/distribution")
def los_distribution():
    where, params = build_where("a.discharge_date", "a.ward_id", ["a.discharge_date IS NOT NULL"])
    sql = f"""
        WITH los AS (
            SELECT CAST(julianday(a.discharge_date) - julianday(a.admit_date) AS INTEGER) AS days
            FROM admissions a
            {where}
        )
        SELECT CASE WHEN days <= 2  THEN '1-2 days'
                    WHEN days <= 5  THEN '3-5 days'
                    WHEN days <= 10 THEN '6-10 days'
                    ELSE '11+ days' END AS stay_band,
               COUNT(*) AS patients
        FROM los
        GROUP BY stay_band
        ORDER BY MIN(days)"""
    return jsonify(query(sql, params))


# ---------- patient flow ----------
@app.get("/flow/daily")
def flow_daily():
    adm_where, adm_params = build_where("a.admit_date", "a.ward_id")
    dis_where, dis_params = build_where("a.discharge_date", "a.ward_id", ["a.discharge_date IS NOT NULL"])
    cal_where, cal_params = build_where("o.occ_date")
    sql = f"""
        WITH adm AS (
            SELECT a.admit_date AS d, COUNT(*) AS n FROM admissions a {adm_where} GROUP BY a.admit_date
        ),
        dis AS (
            SELECT a.discharge_date AS d, COUNT(*) AS n FROM admissions a {dis_where} GROUP BY a.discharge_date
        )
        SELECT c.d AS date,
               COALESCE(adm.n, 0) AS admissions,
               COALESCE(dis.n, 0) AS discharges
        FROM (SELECT DISTINCT o.occ_date AS d FROM daily_occupancy o {cal_where}) c
        LEFT JOIN adm ON adm.d = c.d
        LEFT JOIN dis ON dis.d = c.d
        ORDER BY c.d"""
    return jsonify(query(sql, adm_params + dis_params + cal_params))


if __name__ == "__main__":
    app.run(debug=True, port=5001)
