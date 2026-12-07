"""Persistence outcomes and explicit ownership at the application boundary."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
import streamlit as st
import core.data.db as db


@pytest.fixture
def client():
    result = MagicMock()
    result.auth.get_user.return_value = SimpleNamespace(user=SimpleNamespace(id="owner"))
    return result


@pytest.fixture
def summary():
    return {"total_reps": 1, "clean_reps": 1, "bad_reps": 0,
            "duration_secs": 3, "calories": .25, "avg_rep_score": 90}


def test_save_is_one_atomic_operation_with_retained_workout_id(client, summary):
    client.rpc.return_value.execute.return_value.data = 42
    workout_id = str(uuid4())
    rows = [{"exercise": "curls", "rep_score": 90, "rep_label": "good_rep"}]
    assert db.save_workout(summary, "curls", "owner", rows, workout_id, client) == 42
    name, payload = client.rpc.call_args.args
    assert name == "save_workout"
    assert payload["p_workout_id"] == workout_id
    assert payload["p_reps"][0]["rep_index"] == 0
    assert payload["p_summary"] == summary
    client.table.assert_not_called()


def test_failure_is_visible_and_retry_uses_same_id(client, summary):
    client.rpc.return_value.execute.side_effect = [RuntimeError("response lost"), SimpleNamespace(data=9)]
    workout_id = str(uuid4())
    with pytest.raises(db.PersistenceError, match="Retry"):
        db.save_workout(summary, "curls", "owner", [], workout_id, client)
    assert db.save_workout(summary, "curls", "owner", [], workout_id, client) == 9
    assert [call.args[1]["p_workout_id"] for call in client.rpc.call_args_list] == [workout_id] * 2


def test_unmeasurable_symmetry_remains_null_when_saving_a_rep(client, summary):
    client.rpc.return_value.execute.return_value.data = 42
    rows = [{"exercise": "lunges", "symmetry": None, "range_of_motion": 95,
             "posture": 100, "control": 85, "rep_score": 92, "rep_label": "good_rep"}]
    assert db.save_workout(summary, "lunges", "owner", rows, str(uuid4()), client) == 42
    saved = client.rpc.call_args.args[1]["p_reps"][0]
    assert saved["symmetry"] is None
    assert saved["posture"] == 100


def test_missing_essential_score_is_still_rejected(client, summary):
    with pytest.raises(db.PersistenceError):
        db.save_workout(summary, "lunges", "owner",
                        [{"posture": None, "rep_label": "good_rep"}], str(uuid4()), client)
    client.rpc.assert_not_called()


@pytest.mark.parametrize("returned", [None, [], {}, 0, -1, True])
def test_unconfirmed_workout_response_is_failure(client, summary, returned):
    client.rpc.return_value.execute.return_value.data = returned
    with pytest.raises(db.PersistenceError):
        db.save_workout(summary, "curls", "owner", [], str(uuid4()), client)


def test_wrong_token_owner_cannot_read_or_save(client, summary):
    with pytest.raises(db.PersistenceError):
        db.save_workout(summary, "curls", "victim", [], str(uuid4()), client)
    client.rpc.assert_not_called()
    with patch.object(db, "_get_client", return_value=client), pytest.raises(db.PersistenceError):
        db.get_history(user_id="victim")
    client.table.assert_not_called()


def test_legacy_save_requires_an_explicit_or_session_owner(monkeypatch, summary):
    monkeypatch.setattr(st, "session_state", {})
    with patch.object(db, "save_workout") as save:
        with pytest.raises(db.PersistenceError, match="log in"):
            db.save_session(summary, "curls")
    save.assert_not_called()


def test_latest_history_query_always_has_explicit_owner(client):
    query = client.table.return_value.select.return_value
    query.eq.return_value.not_.is_.return_value.order.return_value.limit.return_value.execute.return_value.data = []
    with patch.object(db, "_get_client", return_value=client):
        assert db.get_latest_session("owner") is None
    query.eq.assert_called_once_with("user_id", "owner")


def test_yoga_metadata_is_not_lost(client):
    client.rpc.return_value.execute.return_value.data = 3
    summary = {"workout_type": "yoga", "hold_secs": 12, "longest_hold_secs": 9,
               "avg_alignment": 88, "pose_completed": True}
    assert db.save_workout(summary, "tree_pose", "owner", [], str(uuid4()), client) == 3
    saved = client.rpc.call_args.args[1]["p_summary"]
    assert saved["hold_secs"] == 12
    assert saved["avg_rep_score"] == 88


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1])
def test_invalid_metrics_are_rejected_before_rpc(client, summary, bad):
    summary["duration_secs"] = bad
    with pytest.raises(db.PersistenceError):
        db.save_workout(summary, "curls", "owner", [], str(uuid4()), client)
    client.rpc.assert_not_called()


def test_rep_detail_count_mismatch_rejected(client, summary):
    summary.update(total_reps=2, clean_reps=2)
    with pytest.raises(db.PersistenceError, match="details"):
        db.save_workout(summary, "curls", "owner", [{"rep_label": "good_rep"}], str(uuid4()), client)


def test_rep_labels_and_aggregate_counts_cannot_disagree(client, summary):
    with pytest.raises(db.PersistenceError, match="labels"):
        db.save_workout(summary, "curls", "owner", [{"rep_label": "bad_rep"}], str(uuid4()), client)
    client.rpc.assert_not_called()


def test_profile_without_confirmation_is_failure(client):
    client.table.return_value.upsert.return_value.execute.return_value.data = []
    with patch.object(db, "_get_client", return_value=client), pytest.raises(db.PersistenceError):
        db.update_user_profile("owner", weight_kg=75)


def test_failed_history_is_not_silently_an_empty_success(client):
    query = client.table.return_value.select.return_value.eq.return_value.not_.is_.return_value
    query.order.return_value.limit.return_value.execute.side_effect = RuntimeError("offline")
    with patch.object(db, "_get_client", return_value=client), pytest.raises(db.PersistenceError):
        db.get_history(user_id="owner")


def test_export_and_delete_use_authenticated_owner_only(client):
    with patch.object(db, "_get_client", return_value=client):
        client.rpc.return_value.execute.return_value.data = {"sessions": []}
        assert db.export_user_data("owner") == {"sessions": []}
        client.rpc.assert_called_with("export_my_data", {})
        client.rpc.return_value.execute.return_value.data = True
        assert db.delete_user_data("owner") is True
        client.rpc.assert_called_with("delete_my_data", {})
        with pytest.raises(db.PersistenceError):
            db.delete_user_data("victim")
