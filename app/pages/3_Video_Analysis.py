"""Upload analysis with session-owned results and retryable durable saving."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import logging
import pandas as pd
import streamlit as st

import core.data.db as db
from core.utils.auth import require_login
from core.utils.config import EXERCISE_CONFIG, YOGA_POSE_CONFIG
from core.utils.icons import ui_alert, get_icon_html
from core.video_analysis import analyze_video_isolated as analyze_video, VideoAnalysisError, VideoLimits

st.set_page_config(page_title="AI Fitness Trainer — Video Analysis", layout="wide")
require_login()
user_id = st.session_state["user_id"]
state_key = "video_analysis_result"
payload = st.session_state.get(state_key)
if payload and payload.get("owner") != user_id:
    st.session_state.pop(state_key, None)
    payload = None

st.markdown(f"<h1>{get_icon_html('feature_video', size=36)} Video Posture Analysis</h1>", unsafe_allow_html=True)
st.caption("Upload a workout clip for rep or yoga hold analysis and an annotated video. Uploaded frames are processed on the server; temporary video files are removed after analysis.")
with st.expander("Recording tips and upload limits"):
    st.markdown("Use good lighting and show the required joints throughout the clip. Record squats, lunges, curls and push-ups from the side; record shoulder presses from the front or a slight angle. Portrait clips retain their proportions with black bars.")
    st.caption("Up to 100 MB, 90 seconds, 4K input and 120 FPS. Shorter clips finish sooner. Up to five analysis attempts per hour. Estimates describe visible motion and do not diagnose injuries or establish exercise safety.")

selection, upload_column = st.columns([1, 2])
with selection:
    category = st.radio("Category", ["Rep-Based Exercise", "Hold-Based Yoga"])
    is_yoga = category == "Hold-Based Yoga"
    options = YOGA_POSE_CONFIG if is_yoga else EXERCISE_CONFIG
    selected_key = st.selectbox("Pose" if is_yoga else "Exercise", list(options),
                                format_func=lambda key: str(options[key]["display_name"]))
    assert selected_key is not None
with upload_column:
    uploaded = st.file_uploader("Upload your workout video", type=["mp4", "mov", "avi", "mkv"])

save_requested = False
if st.button("Analyze Video", type="primary", disabled=uploaded is None, use_container_width=True):
    if uploaded is not None:
        if uploaded.size > VideoLimits().max_bytes:
            ui_alert("The file exceeds 100 MB. Trim or compress it before analysis.", type="error")
        else:
            allowed, reason = db.reserve_upload(user_id, limit=5)
            if not allowed:
                message = ("You have reached the hourly analysis limit (5/hour). Try again later."
                           if reason == "limit_exceeded" else
                           "Could not reserve an analysis attempt. Please try again.")
                ui_alert(message, type="error")
            else:
                bar = st.progress(0.0, text="Opening video…")
                def report_progress(fraction: float, count: int) -> None:
                    bar.progress(fraction, text=f"Processed {count} frames…")
                try:
                    with st.spinner("Analyzing video…"):
                        result = analyze_video(
                            uploaded.getvalue(), selected_key, is_yoga=is_yoga,
                            progress=report_progress,
                        )
                    payload = {"owner": user_id, "result": result,
                               "saved_session_id": None, "save_error": None,
                               "upload_name": uploaded.name}
                    st.session_state[state_key] = payload
                    save_requested = True
                except VideoAnalysisError as exc:
                    ui_alert(str(exc), type="error")
                except Exception:
                    logging.exception("Uploaded video analysis failed")
                    ui_alert("Analysis failed. Please try another clip or retry later.", type="error")
                finally:
                    bar.empty()

if not payload:
    ui_alert("Choose a clip and select Analyze Video to see results. Results and downloads remain available while you use this page.", type="info")
    st.stop()

result = payload["result"]
configuration = YOGA_POSE_CONFIG if result.is_yoga else EXERCISE_CONFIG
label = configuration[result.exercise]["display_name"]
summary = result.summary
st.divider()
st.subheader(f"Analysis: {label}")
st.caption(f"Result for: {payload.get('upload_name', 'previously analyzed clip')}")
st.caption(f"{result.frame_count} frames · {summary['duration_secs']:.1f}s of video · {result.processing_seconds:.1f}s processing time")

if (result.detected_exercise and result.detected_exercise != result.exercise
        and result.detection_confidence >= 0.55):
    detected_label = EXERCISE_CONFIG[result.detected_exercise]["display_name"]
    ui_alert(f"Possible exercise mismatch: motion signals favor **{detected_label}**. Verify the selected exercise before interpreting its scores.", type="warning")

if result.is_yoga:
    columns = list(st.columns(4))
    columns[0].metric("Detected duration", f"{summary['detected_secs']:.1f}s")
    columns[1].metric("Valid alignment duration", f"{summary['hold_secs']:.1f}s")
    columns[2].metric("Longest continuous valid hold", f"{summary['longest_hold_secs']:.1f}s")
    columns[3].metric("Average detected alignment", f"{summary['avg_alignment']:.1f}%")
    target = configuration[result.exercise]["min_hold_secs"]
    st.caption(f"Completion requires {target}s of uninterrupted valid alignment. Detected duration includes frames that fail the alignment checks.")
    if summary["pose_completed"]:
        ui_alert("The required continuous hold was detected in this clip.", type="success")
    elif summary["detected_secs"] == 0:
        ui_alert("No usable pose was detected. Ensure your body is visible with good lighting.", type="warning")
    else:
        ui_alert("The required continuous valid hold was not detected.", type="info")
    if result.yoga_scores:
        st.line_chart(pd.DataFrame(result.yoga_scores).set_index("time_s")[["score"]])
else:
    columns = list(st.columns(5))
    columns[0].metric("Total reps", summary.get("total_reps", 0))
    columns[1].metric("Clean reps", summary.get("clean_reps", 0))
    columns[2].metric("Reps needing correction", summary.get("bad_reps", 0))
    columns[3].metric("Estimated calories", f"{summary.get('calories', 0):.2f} kcal")
    columns[4].metric("Average rep score", f"{summary.get('avg_rep_score', 0):.1f}/100")
    st.caption("A clean rep must satisfy the motion-quality checks as well as the score threshold. Calorie values are fixed estimates per repetition.")
    if result.feature_rows:
        details = pd.DataFrame(result.feature_rows)
        details.insert(0, "Rep #", range(1, len(details) + 1))
        dimensions = [name for name in ("symmetry", "range_of_motion", "posture", "control")
                      if name in details]
        if "rep_score" in details:
            st.line_chart(details.set_index("Rep #")[["rep_score"]])
        if dimensions:
            st.bar_chart(details[dimensions].mean().rename("Average score"))
        st.dataframe(details, hide_index=True, use_container_width=True)
    else:
        ui_alert("No completed reps were detected. Check exercise selection, camera angle, required joint visibility and whether a full repetition appears in the clip.", type="warning")

st.download_button("Download Annotated Video", data=result.annotated_video,
                   file_name=f"annotated_{result.exercise}.mp4", mime="video/mp4",
                   on_click="ignore", use_container_width=True)

# Saving runs on Streamlit's authenticated script thread. A stable workout_id
# makes retries safe even if the first request committed before its reply failed.
if not payload["saved_session_id"]:
    retry_save = st.button("Save / Retry to History", key="video_analysis_save")
    if save_requested or retry_save:
        try:
            session_id = db.save_workout(
                summary, result.exercise, user_id, result.feature_rows, result.workout_id,
            )
            if not session_id:
                raise RuntimeError("History save was not confirmed")
            payload["saved_session_id"] = session_id
            payload["save_error"] = None
        except Exception:
            logging.exception("Could not save uploaded workout")
            payload["save_error"] = True
if payload["saved_session_id"]:
    ui_alert("Saved to your workout history.", type="success")
elif payload["save_error"]:
    ui_alert("History saving failed. Your analysis and download are still available; use Save / Retry to History to retry.", type="warning")
