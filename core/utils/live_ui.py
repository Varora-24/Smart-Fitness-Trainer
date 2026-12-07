"""Script-thread persistence and network configuration for camera pages."""

import json

import streamlit as st

from core.data import db
from core.utils.auth import get_secret


def rtc_configuration():
    servers = [{"urls": ["stun:stun.l.google.com:19302"]}]
    turn_url = get_secret("TURN_URL")
    if turn_url:
        servers.append({"urls": [turn_url], "username": get_secret("TURN_USERNAME") or "",
                        "credential": get_secret("TURN_CREDENTIAL") or ""})
    return {"iceServers": servers}


def remember_processor(ctx, key: str, owner_id: str):
    processor = ctx.video_processor
    previous = st.session_state.get(key)
    if previous is not None and previous.owner_id != owner_id:
        previous.on_ended()
        st.session_state.pop(key, None)
        previous = None
    if processor is not None and processor.owner_id == owner_id:
        if previous is not None and previous is not processor:
            retain_finished(previous, owner_id)
        st.session_state[key] = processor
    return st.session_state.get(key)


def persist_snapshot(snapshot: dict, owner_id: str):
    """Retry the same immutable workout ID; database commits are idempotent."""
    if snapshot.get("owner_id") != owner_id:
        return False
    saved = st.session_state.setdefault("saved_workouts", {})
    key = snapshot["workout_id"]
    if key in saved:
        st.success("Workout saved to your history.")
        return True
    if not snapshot.get("frame_count"):
        return False
    exercises = snapshot.get("exercise") or snapshot["summary"].get("exercises", [])
    exercise = exercises if isinstance(exercises, str) else exercises[0] if len(exercises) == 1 else "mixed"
    try:
        identifier = db.save_workout(snapshot["summary"], exercise, owner_id,
                                     snapshot["feature_rows"], key)
    except db.PersistenceError:
        st.warning("Workout is available in this tab but has not synced. Retry saving or download it.")
        return False
    saved[key] = identifier
    st.success("Workout saved to your history.")
    return True


def render_finalized(snapshot: dict, owner_id: str, prefix: str):
    if snapshot.get("owner_id") != owner_id or not snapshot["ended"]:
        return
    attempted = st.session_state.setdefault("attempted_workouts", set())
    identifier = snapshot["workout_id"]
    if identifier not in attempted:
        attempted.add(identifier)
        persist_snapshot(snapshot, owner_id)
    elif identifier not in st.session_state.get("saved_workouts", {}):
        st.warning("This workout has not synced yet.")
        if st.button("Retry saving workout", key=f"retry_{identifier}"):
            persist_snapshot(snapshot, owner_id)
    else:
        st.success("Workout saved to your history.")
    st.download_button("Download workout summary", json.dumps(snapshot, indent=2),
                       file_name=f"workout_{snapshot['workout_id']}.json", mime="application/json",
                       key=f"{prefix}_json_{snapshot['workout_id']}")


def retain_finished(processor, owner_id):
    if processor is not None and processor.owner_id == owner_id:
        processor.on_ended()
        snapshot = processor.snapshot()
        snapshot["owner_id"] = owner_id
        st.session_state.setdefault("pending_workouts", {})[snapshot["workout_id"]] = snapshot


def render_pending(owner_id):
    for identifier, snapshot in list(st.session_state.get("pending_workouts", {}).items()):
        if snapshot.get("owner_id") != owner_id:
            continue
        with st.expander("Previous workout awaiting review"):
            render_finalized(snapshot, owner_id, "pending")
        if identifier in st.session_state.get("saved_workouts", {}):
            del st.session_state["pending_workouts"][identifier]
