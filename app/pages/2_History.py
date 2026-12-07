"""Authenticated workout history and personal-data controls."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import json
import pandas as pd
import streamlit as st
import core.data.db as db
from core.utils.auth import require_login, _clear_session

st.set_page_config(page_title="Workout History", layout="wide")
require_login()
user_id = st.session_state["user_id"]
st.title("Workout History")
st.caption("Saved workouts for your account. Complete and save a session to include it here.")
if st.session_state.pop("data_deleted_notice", False):
    st.success("Your saved profile and workout history were deleted.")

try:
    sessions = db.get_history(user_id=user_id, limit=200)
except db.PersistenceError as exc:
    st.error(str(exc))
    sessions = []

latest_tab, trends_tab, data_tab = st.tabs(["Latest Workout", "Recent Trends", "Your Data"])
with latest_tab:
    if not sessions:
        st.info("No saved workouts were returned. Complete a workout or retry if the connection failed.")
    else:
        latest = sessions[0]
        details = latest.get("summary") or {}
        st.subheader(str(latest["exercise"]).replace("_", " ").title())
        st.caption(str(latest.get("started_at", "")))
        columns = st.columns(4)
        if latest.get("workout_type") in {"yoga", "surya_namaskar"}:
            valid_hold = details.get("hold_secs", details.get("valid_hold_secs", 0))
            alignment = details.get("avg_alignment", latest.get("avg_rep_score", 0))
            columns[0].metric("Valid hold", f"{valid_hold:.1f} s")
            columns[1].metric("Longest hold", f"{details.get('longest_hold_secs', 0):.1f} s")
            columns[2].metric("Alignment", f"{alignment:.1f}%")
            columns[3].metric("Completed", "Yes" if details.get("pose_completed") else "No")
        else:
            columns[0].metric("Total Reps", latest.get("total_reps", 0))
            columns[1].metric("Clean / Bad", f"{latest.get('clean_reps', 0)} / {latest.get('bad_reps', 0)}")
            columns[2].metric("Avg Form Score", f"{latest.get('avg_rep_score', 0):.1f}%")
            columns[3].metric("Est. Calories", f"{latest.get('calories', 0):.2f} kcal")
        st.metric("Duration", f"{latest.get('duration_secs', 0):.1f} s")

with trends_tab:
    st.caption("These totals cover the most recent 200 saved workouts returned by the database.")
    if sessions:
        frame = pd.DataFrame(sessions)
        frame["date"] = pd.to_datetime(frame["date"], utc=True, errors="coerce")
        columns = st.columns(4)
        columns[0].metric("Workouts Shown", len(frame))
        columns[1].metric("Reps Shown", int(frame["total_reps"].sum()))
        columns[2].metric("Est. Calories Shown", f"{frame['calories'].sum():.1f} kcal")
        columns[3].metric("Avg Score Shown", f"{frame['avg_rep_score'].mean():.1f}%")
        st.bar_chart(frame.set_index("date")[["total_reps", "clean_reps"]])
        st.line_chart(frame.set_index("date")[["avg_rep_score"]])
        st.dataframe(frame.drop(columns=["summary"], errors="ignore"), use_container_width=True)
    else:
        st.info("No saved history is available.")

with data_tab:
    st.write("Export your saved profile, workouts, rep details, and upload records as JSON.")
    if st.button("Prepare my data export"):
        try:
            export = db.export_user_data(user_id)
            st.session_state["personal_export"] = {
                "user_id": user_id, "data": json.dumps(export, indent=2, allow_nan=False)
            }
        except db.PersistenceError as exc:
            st.error(str(exc))
    saved_export = st.session_state.get("personal_export")
    if saved_export and saved_export["user_id"] == user_id:
        st.download_button("Download my data", saved_export["data"],
                           file_name="my_fitness_data.json", mime="application/json")
    st.divider()
    st.write("Delete your saved profile and all workout/rep history. This cannot be undone.")
    st.caption(
        "Your login account remains active. Recent upload records remain for abuse prevention. "
        "Active workouts will stop and unsaved results in this browser will be discarded. "
        "Contact the deployment administrator to delete your login account."
    )
    confirmed = st.checkbox("I understand that my saved profile and workout history will be deleted.")
    if st.button("Delete my saved data", disabled=not confirmed):
        try:
            db.delete_user_data(user_id)
            _clear_session(preserve_auth=True)
            st.session_state["data_deleted_notice"] = True
            st.rerun()
        except db.PersistenceError as exc:
            st.error(str(exc))
