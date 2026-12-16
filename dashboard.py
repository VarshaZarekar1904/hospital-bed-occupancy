"""Streamlit dashboard for bed occupancy and length of stay. Talks to the Flask API."""
import os
from datetime import date, datetime, timedelta

import pandas as pd
import plotly.express as px
import requests
import streamlit as st

st.set_page_config(page_title="Bed Occupancy Monitor", page_icon="🛏️", layout="wide")
st.title("🛏️ Hospital Bed Occupancy & Resource Monitoring")
st.caption("Synthetic data only. No real patient information.")

API = st.sidebar.text_input("Flask API URL", os.getenv("API_URL", "http://127.0.0.1:5001"))
STATUS_COLORS = {"Normal": "#2e8b57", "High": "#f0a30a", "Critical": "#d62728"}


@st.cache_data(ttl=30)
def fetch(path, params=None):
    r = requests.get(f"{API}{path}", params=params, timeout=10)
    r.raise_for_status()
    return r.json()


def show_chart(fig):
    """Works on both old and new Streamlit versions."""
    try:
        st.plotly_chart(fig, width="stretch")
    except Exception:
        st.plotly_chart(fig, use_container_width=True)


def show_table(df):
    try:
        st.dataframe(df, width="stretch", hide_index=True)
    except Exception:
        st.dataframe(df, use_container_width=True, hide_index=True)


try:
    fetch("/health")
except requests.RequestException:
    st.error(f"Cannot reach the API at {API}. Start it with: python app.py")
    st.stop()

meta = fetch("/meta")
if not meta["max_date"]:
    st.error("The database is empty. Run: python generate_data.py  then  python etl.py")
    st.stop()

wards = fetch("/wards")
max_date = datetime.strptime(meta["max_date"], "%Y-%m-%d").date()
min_date = datetime.strptime(meta["min_date"], "%Y-%m-%d").date()

# ---------------- Sidebar filters ----------------
st.sidebar.header("Filters")
ward_choice = st.sidebar.selectbox(
    "Ward", [None] + wards, format_func=lambda w: "All wards" if w is None else w["ward_name"])
date_range = st.sidebar.date_input(
    "Date range", value=(max(min_date, max_date - timedelta(days=60)), max_date),
    min_value=min_date, max_value=max_date)

filters = {}
if ward_choice:
    filters["ward_id"] = ward_choice["ward_id"]
if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
    filters["start_date"] = date_range[0].isoformat()
    filters["end_date"] = date_range[1].isoformat()
else:
    st.sidebar.info("Pick both a start date and an end date.")

tab_now, tab_trend, tab_los, tab_quality = st.tabs(
    ["🚨 Current occupancy", "📈 Trends & flow", "⏱️ Length of stay", "🧹 Data quality"])

# ---------------- Current occupancy ----------------
with tab_now:
    cur = pd.DataFrame(fetch("/occupancy/current"))
    st.caption(f"As of {cur['as_of'].iloc[0]} (latest day in the data). Ward filter and dates do not apply here.")

    for row in cur.itertuples():
        if row.status == "Critical":
            st.error(f"🔴 {row.ward}: {row.occupancy_rate}% occupied. Only {row.available_beds} bed(s) free.")
        elif row.status == "High":
            st.warning(f"🟠 {row.ward}: {row.occupancy_rate}% occupied. {row.available_beds} bed(s) free.")
    if (cur["status"] == "Normal").all():
        st.success("All wards have comfortable bed availability.")

    total, occupied = int(cur["total_beds"].sum()), int(cur["occupied_beds"].sum())
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total beds", total)
    c2.metric("Occupied", occupied)
    c3.metric("Available", total - occupied)
    c4.metric("Hospital occupancy", f"{round(100 * occupied / total, 1)}%")

    fig = px.bar(cur, x="ward", y="occupancy_rate", color="status", text="occupancy_rate",
                 color_discrete_map=STATUS_COLORS, title="Occupancy rate by ward (%)")
    fig.add_hline(y=85, line_dash="dash", annotation_text="High (85%)")
    fig.add_hline(y=95, line_dash="dash", annotation_text="Critical (95%)")
    fig.update_yaxes(range=[0, 105])
    show_chart(fig)
    show_table(cur[["ward", "total_beds", "occupied_beds", "available_beds", "occupancy_rate", "status"]])

# ---------------- Trends & flow ----------------
with tab_trend:
    hosp = pd.DataFrame(fetch("/occupancy/hospital-trend", filters))
    if hosp.empty:
        st.warning("No data for these filters.")
    else:
        title = "Hospital occupancy (%) with 7-day average" if not ward_choice else \
            f"{ward_choice['ward_name']} occupancy (%) with 7-day average"
        show_chart(px.line(hosp, x="date", y=["occupancy_rate", "avg_7day"], title=title))

        ward_trend = pd.DataFrame(fetch("/occupancy/trend", filters))
        show_chart(px.line(ward_trend, x="date", y="occupancy_rate", color="ward",
                           title="Occupancy rate by ward (%)"))

        flow = pd.DataFrame(fetch("/flow/daily", filters))
        show_chart(px.bar(flow, x="date", y=["admissions", "discharges"], barmode="group",
                          title="Daily admissions vs discharges"))

# ---------------- Length of stay ----------------
with tab_los:
    st.caption("Based on patients discharged in the selected date range.")
    los = pd.DataFrame(fetch("/los/by-ward", filters))
    if los.empty:
        st.warning("No discharges for these filters.")
    else:
        left, right = st.columns(2)
        with left:
            show_chart(px.bar(los, x="ward", y="avg_los_days", text="avg_los_days",
                              title="Average length of stay (days)"))
        with right:
            dist = pd.DataFrame(fetch("/los/distribution", filters))
            show_chart(px.bar(dist, x="stay_band", y="patients", title="Patients by length-of-stay band"))
        show_table(los)

# ---------------- Data quality ----------------
with tab_quality:
    run = fetch("/etl/last-run")
    if not run:
        st.info("No ETL run recorded yet. Run: python etl.py")
    else:
        st.write(f"Last ETL run: **{run['run_at']}**")
        q1, q2, q3 = st.columns(3)
        q1.metric("Rows read", f"{run['rows_in']:,}")
        q2.metric("Rows loaded", f"{run['rows_loaded']:,}")
        removed = run["rows_in"] - run["rows_loaded"]
        q3.metric("Rows rejected", f"{removed:,}", f"{round(100 * removed / run['rows_in'], 1)}% of input",
                  delta_color="off")
        issues = pd.DataFrame({
            "issue": ["Missing values", "Duplicates", "Invalid dates", "Discharge before admit", "Unknown ward"],
            "rows_removed": [run["missing_values_removed"], run["duplicates_removed"],
                             run["invalid_dates_removed"], run["bad_date_range_removed"],
                             run["unknown_ward_removed"]],
        })
        show_chart(px.bar(issues, x="issue", y="rows_removed", text="rows_removed",
                          title="Rows rejected by each data-quality check"))
