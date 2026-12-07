"""Reconnect recovery and account boundaries for live workout persistence."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.utils import live_ui


class Processor:
    def __init__(self, owner_id="user-a", workout_id="workout-a"):
        self.owner_id = owner_id
        self.ended = False
        self.state = {
            "owner_id": owner_id, "workout_id": workout_id,
            "summary": {"exercises": ["curls"]}, "exercise": ["curls"],
            "feature_rows": [], "frame_count": 3,
        }

    def on_ended(self):
        self.ended = True

    def snapshot(self):
        return {**deepcopy(self.state), "ended": self.ended}


@pytest.fixture
def ui(monkeypatch):
    fake = SimpleNamespace(session_state={}, success=Mock(), warning=Mock(),
                           button=Mock(return_value=False), download_button=Mock())
    monkeypatch.setattr(live_ui, "st", fake)
    return fake


def test_reconnect_retains_owned_workout_and_retries_same_id(ui, monkeypatch):
    previous = Processor()
    replacement = Processor(workout_id="workout-b")
    ui.session_state["processor"] = previous
    save = Mock(side_effect=[live_ui.db.PersistenceError("offline"), 42])
    monkeypatch.setattr(live_ui.db, "save_workout", save)

    assert live_ui.remember_processor(SimpleNamespace(video_processor=replacement),
                                     "processor", "user-a") is replacement
    pending = ui.session_state["pending_workouts"]["workout-a"]
    assert previous.ended and pending["owner_id"] == "user-a"
    live_ui.render_finalized(pending, "user-a", "pending")
    assert "workout-a" not in ui.session_state["saved_workouts"]
    assert ui.download_button.call_count == 1
    assert ui.download_button.call_args.kwargs["file_name"] == "workout_workout-a.json"

    ui.button.return_value = True
    live_ui.render_finalized(pending, "user-a", "pending")
    assert ui.session_state["saved_workouts"]["workout-a"] == 42
    assert save.call_count == 2
    assert save.call_args_list[0].args == save.call_args_list[1].args
    live_ui.render_finalized(pending, "user-a", "pending")
    assert save.call_count == 2


def test_other_accounts_processor_is_stopped_without_retaining_data(ui):
    previous = Processor(owner_id="user-b")
    ui.session_state["processor"] = previous
    assert live_ui.remember_processor(SimpleNamespace(video_processor=None),
                                     "processor", "user-a") is None
    assert previous.ended
    assert "pending_workouts" not in ui.session_state


def test_foreign_snapshot_cannot_be_saved_rendered_or_relabelled(ui, monkeypatch):
    other = Processor(owner_id="user-b")
    other.on_ended()
    save = Mock()
    monkeypatch.setattr(live_ui.db, "save_workout", save)
    assert not live_ui.persist_snapshot(other.snapshot(), "user-a")
    live_ui.render_finalized(other.snapshot(), "user-a", "pending")
    live_ui.retain_finished(other, "user-a")
    save.assert_not_called()
    ui.download_button.assert_not_called()
    assert not ui.session_state


def test_same_processor_refresh_does_not_finalize_or_duplicate_pending(ui):
    processor = Processor()
    ctx = SimpleNamespace(video_processor=processor)
    for _ in range(3):
        assert live_ui.remember_processor(ctx, "processor", "user-a") is processor
    assert not processor.ended
    assert "pending_workouts" not in ui.session_state
