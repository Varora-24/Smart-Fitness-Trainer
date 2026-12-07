"""Authenticated persistence, used only from the Streamlit script thread.

Workout aggregates and reps are committed atomically by an idempotent RPC.
Failures propagate to the caller; there are no hidden background writers.
Apply the versioned Supabase migrations before using these functions.
"""
import json
import logging
import math
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import streamlit as st
import core.utils.auth as auth

logger = logging.getLogger(__name__)


class PersistenceError(RuntimeError):
    """The requested operation was not confirmed by the authenticated database."""


def _get_client():
    return auth.get_authenticated_client()


def _owned_client(user_id: str | None, client=None):
    """Verify actual token identity; never trust only a caller-supplied owner ID."""
    try:
        client = client if client is not None else _get_client()
        response = client.auth.get_user()
        actual_id = response.user.id if response.user else None
        if not user_id or actual_id != user_id:
            raise PermissionError("The requested data does not belong to the authenticated user.")
        return client
    except Exception as exc:
        raise PersistenceError("Please log in again before accessing saved data.") from exc


def _execute(operation, message: str):
    try:
        return operation.execute()
    except Exception as exc:
        logger.warning("Database operation failed: %s", message)
        raise PersistenceError(message) from exc


def init_db() -> None:
    """Schema creation is performed with supabase/migrations, never at runtime."""


def get_user_profile(user_id: str) -> dict | None:
    client = _owned_client(user_id)
    result = _execute(client.table("profiles").select("*").eq("id", user_id),
                      "Could not load your profile.")
    return result.data[0] if result.data else None


def update_user_profile(user_id: str, **fields: object) -> bool:
    allowed = {"display_name", "weight_kg", "height_cm", "age", "sex", "activity_level", "fitness_goal"}
    values = {key: value for key, value in fields.items() if key in allowed}
    if not values:
        raise PersistenceError("No supported profile fields were provided.")
    values["id"] = user_id
    client = _owned_client(user_id)
    result = _execute(client.table("profiles").upsert(values), "Your profile was not saved.")
    if not result.data:
        raise PersistenceError("The database did not confirm the profile update.")
    return True


def _number(value: Any, low: float = 0.0, high: float = 1e9) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise PersistenceError("Workout metrics must be finite numbers.") from exc
    if not math.isfinite(number) or not low <= number <= high:
        raise PersistenceError("Workout metrics are outside the supported range.")
    return number


def _summary_payload(summary: dict) -> dict:
    result = dict(summary)
    for key in ("total_reps", "clean_reps", "bad_reps"):
        value = _number(result.get(key, 0), high=100000)
        if not value.is_integer():
            raise PersistenceError("Rep counts must be whole numbers.")
        result[key] = int(value)
    if result["total_reps"] != result["clean_reps"] + result["bad_reps"]:
        raise PersistenceError("Total reps must equal clean plus bad reps.")
    for key in ("calories", "duration_secs"):
        result[key] = _number(result.get(key, 0))
    result["avg_rep_score"] = _number(
        result.get("avg_rep_score", result.get("avg_alignment", 0)), high=100
    )
    if result.get("workout_type", "rep") not in {"rep", "yoga", "surya_namaskar"}:
        raise PersistenceError("Unsupported workout type.")
    try:
        json.dumps(result, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise PersistenceError("Workout results contain unsupported values.") from exc
    return result


def save_workout(summary: dict, exercise: str, user_id: str, feature_rows: list,
                 workout_id: str, client=None) -> int:
    """Atomically save one final result. Retry with the SAME UUID after failure.

    Reusing a UUID returns the already committed result without duplicating reps.
    The first committed payload is immutable; editing a result needs a new UUID.
    Extra yoga/hold metrics are retained in sessions.summary JSONB.
    """
    try:
        UUID(str(workout_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise PersistenceError("A stable workout UUID is required.") from exc
    if not isinstance(exercise, str) or not 1 <= len(exercise) <= 100:
        raise PersistenceError("A valid exercise key is required.")
    values = _summary_payload(summary)
    if len(feature_rows) > 10000:
        raise PersistenceError("Too many reps in one workout.")
    rows = []
    for index, row in enumerate(feature_rows):
        label = row.get("rep_label", "bad_rep")
        if label not in {"good_rep", "bad_rep"}:
            raise PersistenceError("Unsupported rep label.")
        rows.append({
            "rep_index": index, "exercise": str(row.get("exercise", exercise))[:100],
            "symmetry": None if row.get("symmetry") is None else _number(row["symmetry"], high=100),
            **{key: _number(row.get(key, 0), high=100) for key in (
                "range_of_motion", "posture", "control", "rep_score")},
            "rep_label": label,
        })
    if values["total_reps"] != len(rows) and rows:
        raise PersistenceError("Rep details do not match the workout rep count.")
    if rows and (
        sum(row["rep_label"] == "good_rep" for row in rows) != values["clean_reps"]
        or sum(row["rep_label"] == "bad_rep" for row in rows) != values["bad_reps"]
    ):
        raise PersistenceError("Rep labels do not match the workout rep counts.")
    client = _owned_client(user_id, client)
    response = _execute(client.rpc("save_workout", {
        "p_workout_id": str(workout_id), "p_exercise": exercise,
        "p_summary": values, "p_reps": rows,
    }), "Your workout was not confirmed saved. Retry with the same workout ID.")
    try:
        if isinstance(response.data, bool):
            raise ValueError("Expected a numeric workout ID, not a status flag.")
        session_id = int(response.data)
    except (ValueError, TypeError) as exc:
        raise PersistenceError("The database did not confirm a workout ID.") from exc
    if session_id <= 0:
        raise PersistenceError("The database returned an invalid workout ID.")
    return session_id


def save_session(summary_dict: dict, exercise: str, user_id: str | None = None) -> int:
    """Compatibility wrapper. Prefer save_workout with a retained idempotency ID."""
    owner = user_id or st.session_state.get("user_id")
    if not isinstance(owner, str) or not owner:
        raise PersistenceError("Please log in before saving a workout.")
    return save_workout(summary_dict, exercise, owner, [], str(uuid4()))


def update_session(session_id: int, summary_dict: dict) -> bool:
    owner = st.session_state.get("user_id")
    client = _owned_client(owner)
    values = _summary_payload(summary_dict)
    result = _execute(client.table("sessions").update({
        **{key: values[key] for key in (
            "total_reps", "clean_reps", "bad_reps", "calories", "duration_secs", "avg_rep_score")},
        "summary": values, "finalized_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", session_id).eq("user_id", owner), "Workout update was not saved.")
    if not result.data:
        raise PersistenceError("No owned session was updated.")
    return True


def save_rep(session_id: int, row: dict) -> bool:
    """Legacy synchronous write. New finalization uses atomic save_workout."""
    owner = st.session_state.get("user_id")
    client = _owned_client(owner)
    session = _execute(client.table("sessions").select("id").eq("id", session_id)
                       .eq("user_id", owner), "Could not verify the rep owner.")
    if not session.data:
        raise PersistenceError("No owned workout exists for this rep.")
    values = {key: row.get(key, 0) for key in (
        "exercise", "symmetry", "range_of_motion", "posture", "control", "rep_score", "rep_label")}
    result = _execute(client.table("reps").insert({"session_id": session_id, **values}),
                      "The rep was not saved.")
    if not result.data:
        raise PersistenceError("The database did not confirm the rep write.")
    return True


def get_history(exercise: str | None = None, limit: int = 50,
                user_id: str | None = None) -> list:
    owner = user_id or st.session_state.get("user_id")
    client = _owned_client(owner)
    query = client.table("sessions").select("*").eq("user_id", owner)
    query = query.not_.is_("finalized_at", "null")
    if exercise:
        query = query.eq("exercise", exercise)
    result = _execute(query.order("started_at", desc=True).limit(min(max(limit, 1), 1000)),
                      "Could not load your workout history.")
    return [{**row, "date": row.get("started_at", "")} for row in result.data]


def get_latest_session(user_id: str) -> dict | None:
    rows = get_history(user_id=user_id, limit=1)
    return rows[0] if rows else None


def get_reps_for_user(user_id: str, limit: int = 200) -> list:
    client = _owned_client(user_id)
    result = _execute(client.table("reps").select("*,sessions!inner(user_id)")
                      .eq("sessions.user_id", user_id).order("created_at", desc=True)
                      .limit(min(max(limit, 1), 10000)), "Could not load your rep history.")
    return [{key: value for key, value in {**row, "timestamp": row.get("created_at", "")}.items()
             if key != "sessions"} for row in result.data]


def get_user_by_email(email: str) -> dict | None:
    user_id = st.session_state.get("user_id")
    return get_user_profile(user_id) if user_id else None


def reserve_upload(user_id: str, limit: int = 5, client=None) -> tuple[bool, str]:
    """Atomically check and consume one server-enforced hourly upload permit."""
    if limit != 5:
        raise ValueError("The upload limit is fixed at 5 per hour on the server.")
    try:
        client = _owned_client(user_id, client)
        result = _execute(client.rpc("reserve_upload", {}), "Could not reserve an upload permit.")
        if result.data is True:
            return True, ""
        if result.data is False:
            return False, "limit_exceeded"
        return False, "db_error"
    except PersistenceError:
        return False, "db_error"


def check_upload_limit(user_id: str, limit: int = 5) -> tuple[bool, str]:
    """Deprecated: now RESERVES a permit atomically; do not call log_upload after it."""
    return reserve_upload(user_id, limit)


def log_upload(user_id: str) -> None:
    raise PersistenceError("Use reserve_upload once; separate quota logging is unsupported.")


def export_user_data(user_id: str) -> dict:
    client = _owned_client(user_id)
    result = _execute(client.rpc("export_my_data", {}), "Could not export your saved data.")
    if not isinstance(result.data, dict):
        raise PersistenceError("The database did not return a complete export.")
    return result.data


def delete_user_data(user_id: str) -> bool:
    """Delete saved profile/workouts; account and one-hour abuse records remain."""
    client = _owned_client(user_id)
    result = _execute(client.rpc("delete_my_data", {}), "Your saved data was not deleted.")
    if result.data is not True:
        raise PersistenceError("The database did not confirm deletion.")
    return True
