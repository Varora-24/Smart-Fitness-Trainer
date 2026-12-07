import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import streamlit as st
from streamlit_webrtc import webrtc_streamer, VideoProcessorBase
from typing import cast

from core.tracking.live_processors import YogaVideoProcessor
from core.tracking.surya_namaskar_tracker import SURYA_NAMASKAR_STEPS
from core.utils.auth import require_login
from core.utils.config import YOGA_POSE_CONFIG
from core.utils.live_ui import (
    remember_processor, render_finalized, rtc_configuration, retain_finished, render_pending,
)
from core.utils.ui_utils import display_reference_image, render_tts_bridge

st.set_page_config(page_title="Yoga Coach", layout="wide")
require_login()
owner_id = st.session_state["user_id"]
st.title("Yoga Coach")
st.caption("Camera frames are processed on this server. Finalized hold metrics are saved to your account; "
           "this page does not record camera video.")
mode_label = st.selectbox("Practice", ["Single pose", "Surya Namaskar"])
mode = "surya_namaskar" if mode_label == "Surya Namaskar" else "single_pose"
labels = {cfg["display_name"]: key for key, cfg in YOGA_POSE_CONFIG.items()}
label = st.selectbox("Pose", list(labels), disabled=mode != "single_pose")
selected = labels[label]
key = f"yoga_processor_{owner_id}"
generation = f"yoga_generation_{owner_id}"
st.session_state.setdefault(generation, 0)
current = st.session_state.get(key)
if current and not current.ended and (current.mode != mode or current.pose_key != selected):
    st.info("End this practice and start a new one to change the pose or sequence.")
if st.button("Start a new practice", disabled=bool(current and not current.ended)):
    retain_finished(current, owner_id)
    st.session_state[generation] += 1
    st.session_state.pop(key, None)
    current = None
if st.button("End practice & save", disabled=current is None or current.ended) and current is not None:
    current.on_ended()
    st.rerun()

ctx = webrtc_streamer(
    key=f"yoga-{st.session_state[generation]}",
    video_processor_factory=lambda: cast(VideoProcessorBase, YogaVideoProcessor(selected, mode, owner_id)),
    rtc_configuration=rtc_configuration(),
    desired_playing_state=False if current and current.ended else None,
    media_stream_constraints={"video": {"width": {"ideal": 640}, "height": {"ideal": 480},
                                         "frameRate": {"ideal": 15, "max": 15}}, "audio": False},
    async_processing=True,
)
remember_processor(ctx, key, owner_id)


@st.fragment(run_every=1)
def yoga_stats():
    processor = remember_processor(ctx, key, owner_id)
    if processor is None:
        st.info("Start the camera and keep your required joints visible.")
        display_reference_image(YOGA_POSE_CONFIG[selected])
        return
    state = processor.snapshot()
    if state["error"]:
        st.error(state["error"])
    st.metric("Alignment", f"{state['alignment_score']:.0f}%")
    st.metric("Valid hold time", f"{state['summary']['valid_hold_secs']:.1f}s")
    if processor.mode == "surya_namaskar":
        cfg = SURYA_NAMASKAR_STEPS[state["step_idx"]]
        st.subheader(cfg["name"])
        target = cfg["duration"]
        if cfg["mode"] == "fallback":
            st.info("Guided timed step: alignment is not measured for this step.")
    else:
        cfg = YOGA_POSE_CONFIG[processor.pose_key]
        target = cfg["min_hold_secs"]
        st.subheader(cfg["display_name"])
    st.progress(min(state["hold_duration_secs"] / max(target, 1), 1.0),
                text=f"Current hold: {state['hold_duration_secs']:.1f}s / {target}s")
    if state["active_feedback"]:
        st.info(state["active_feedback"])
    if state["pose_completed"]:
        st.success("Practice target completed.")
    display_reference_image(cfg)
    phrase, ts = processor.voice.get_browser_phrase()
    render_tts_bridge(phrase, ts, key_prefix="yoga")
    render_finalized(state, owner_id, "yoga")


yoga_stats()
render_pending(owner_id)
