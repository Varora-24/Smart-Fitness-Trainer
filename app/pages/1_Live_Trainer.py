import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import streamlit as st
from streamlit_webrtc import webrtc_streamer, VideoProcessorBase
from typing import cast

from core.tracking.live_processors import LiveVideoProcessor
from core.utils.auth import require_login
from core.utils.config import EXERCISE_CONFIG
from core.utils.live_ui import (
    remember_processor, render_finalized, rtc_configuration, retain_finished, render_pending,
)
from core.utils.ui_utils import display_reference_image, render_tts_bridge

st.set_page_config(page_title="Fitness Trainer — Live", layout="wide")
require_login()
owner_id = st.session_state["user_id"]
st.title("Live Fitness Trainer")
st.caption("Camera frames are sent securely to this server for pose analysis. Finalized workout metrics "
           "are saved to your account; camera frames are not recorded by this page.")

labels = {cfg["display_name"]: key for key, cfg in EXERCISE_CONFIG.items()}
label = st.selectbox("Exercise", list(labels))
selected = labels[label]
auto_mode = st.checkbox("Auto-detect exercise", value=False)
show_debug = st.checkbox("Show debug overlay", value=False)
key = f"live_processor_{owner_id}"
state_key = f"live_generation_{owner_id}"
st.session_state.setdefault(state_key, 0)
current = st.session_state.get(key)
if current and not current.ended:
    current.configure(selected, auto_mode, show_debug)

if st.button("Start a new workout", disabled=bool(current and not current.ended)):
    retain_finished(current, owner_id)
    st.session_state[state_key] += 1
    st.session_state.pop(key, None)
    current = None

if st.button("End session & save", disabled=current is None or current.ended) and current is not None:
    current.on_ended()
    st.rerun()

ctx = webrtc_streamer(
    key=f"fitness-live-{st.session_state[state_key]}",
    video_processor_factory=lambda: cast(VideoProcessorBase, LiveVideoProcessor(selected, owner_id)),
    rtc_configuration=rtc_configuration(),
    desired_playing_state=False if current and current.ended else None,
    media_stream_constraints={"video": {"width": {"ideal": 640, "max": 800},
                                         "height": {"ideal": 480, "max": 600},
                                         "frameRate": {"ideal": 15, "max": 15}}, "audio": False},
    async_processing=True,
)
remember_processor(ctx, key, owner_id)


@st.fragment(run_every=1)
def live_stats():
    processor = remember_processor(ctx, key, owner_id)
    if processor is None:
        st.info("Start the camera to begin. Choose a full-body side view and keep the required joints visible.")
        return
    state = processor.snapshot()
    s = state["summary"]
    cols = st.columns(4)
    for col, title, value in zip(cols, ["Reps", "Clean / bad", "Duration", "Average score"],
                                  [s["total_reps"], f"{s['clean_reps']} / {s['bad_reps']}",
                                   f"{s['duration_secs']:.1f}s", f"{s['avg_rep_score']:.1f}%"]):
        col.metric(title, value)
    if state["error"]:
        st.error(state["error"])
    phrase, ts = processor.pipeline.voice.get_browser_phrase()
    render_tts_bridge(phrase, ts, key_prefix="live")
    render_finalized(state, owner_id, "live")
    if state["ended"]:
        st.download_button("Download my rep measurements", processor.csv_bytes(),
                           file_name=f"reps_{state['workout_id']}.csv", mime="text/csv",
                           key=f"rep_export_{state['workout_id']}")
    elif state["seconds_since_frame"] is not None and state["seconds_since_frame"] > 5:
        st.warning("No recent camera frames. Check the camera connection or end this workout.")


live_stats()
render_pending(owner_id)
st.subheader(f"Guide: {label}")
display_reference_image(EXERCISE_CONFIG[selected])
st.write(EXERCISE_CONFIG[selected].get("description", ""))
st.caption("Scores are estimates from visible joints. A low-confidence view cannot establish safe form.")
