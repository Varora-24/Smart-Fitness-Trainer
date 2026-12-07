"""Exercise the actual WebRTC processors without native models, cloud I/O or UI."""
import asyncio
import threading
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import av
import numpy as np
import pytest

from core.tracking import live_processors as live
from tests.test_yoga_tracker import LANDMARKS


class Slots:
    def __init__(self):
        self.available = True
        self.acquired = self.released = 0

    def acquire(self, blocking=False):
        if not self.available:
            return False
        self.available = False
        self.acquired += 1
        return True

    def release(self):
        assert not self.available, "Stream slot released twice"
        self.available = True
        self.released += 1


class FakeDetector:
    def __init__(self):
        self.closed = 0
        self.results = SimpleNamespace(pose_landmarks=SimpleNamespace(
            landmark=[SimpleNamespace(visibility=1.0) for _ in range(33)]))
        self.fail = False

    def find_pose(self, image, **kwargs):
        if self.fail:
            raise ValueError("native detector failure")
        return image

    def find_position(self, image, **kwargs):
        return deepcopy(LANDMARKS)

    def close(self):
        self.closed += 1


class FakeSession:
    def __init__(self):
        self.feature_rows = []
        self.workout_id = "test-workout"

    def csv_bytes(self):
        return b"exercise,rep_score\ncurls,90\n"


class FakePipeline:
    def __init__(self, exercise_key, in_setup):
        self.current_key = exercise_key
        self.session = FakeSession()
        self.detector = FakeDetector()
        self.finalized = False
        self.finalize_calls = self.close_calls = 0
        self.seen = []
        self.auto_mode = self.show_debug = False
        self.fail = False

    def process_frame(self, image, current_time):
        if self.fail:
            raise ValueError("inference error")
        assert not self.finalized
        self.seen.append((int(image[0, 0, 0]), current_time))
        self.session.feature_rows.append({"exercise": self.current_key, "nested": {"score": 90}})
        return image

    def set_exercise(self, exercise_key):
        self.current_key = exercise_key

    def get_summary(self):
        return {"total_reps": len(self.seen),
                "exercises": sorted({row["exercise"] for row in self.session.feature_rows}),
                "nested": {"values": [90]}}

    def finalize(self):
        self.finalize_calls += 1
        self.finalized = True
        return self.get_summary()

    def close(self):
        self.close_calls += 1
        self.detector.close()


@pytest.fixture
def slots(monkeypatch):
    slots = Slots()
    monkeypatch.setattr(live, "_STREAM_SLOTS", slots)
    return slots


def frame(value=0):
    return av.VideoFrame.from_ndarray(np.full((8, 8, 3), value, dtype=np.uint8), format="bgr24")


@pytest.mark.parametrize("kind", ["exercise", "yoga"])
def test_repeated_construct_and_end_releases_model_and_slot_once(kind, slots, monkeypatch):
    thread = Mock(side_effect=AssertionError("Processor must not start its own thread"))
    monkeypatch.setattr(live.threading, "Thread", thread)
    for _ in range(4):
        processor = (live.LiveVideoProcessor(pipeline_factory=FakePipeline) if kind == "exercise"
                     else live.YogaVideoProcessor(detector_factory=FakeDetector))
        resource = processor.pipeline.detector if kind == "exercise" else processor.detector
        processor.on_ended()
        processor.on_ended()
        assert resource.closed == 1
        assert processor.ended
    assert slots.acquired == slots.released == 4
    thread.assert_not_called()


def test_only_latest_queued_frame_is_processed_and_finalize_freezes_counting(slots):
    processor = live.LiveVideoProcessor(pipeline_factory=FakePipeline)
    output = asyncio.run(processor.recv_queued([frame(1), frame(2), frame(3)]))
    assert len(output) == 1
    assert [value for value, _ in processor.pipeline.seen] == [3]
    assert asyncio.run(processor.recv_queued([])) == []
    processor.on_ended()
    frozen = processor.snapshot()
    incoming = frame(4)
    assert processor.recv(incoming) is incoming
    processor.configure("curls")
    assert processor.pipeline.current_key == "squats"
    assert processor.snapshot()["summary"] == frozen["summary"]
    assert processor.pipeline.finalize_calls == processor.pipeline.close_calls == 1


def test_configuration_switch_keeps_workout_aggregate(slots):
    processor = live.LiveVideoProcessor(owner_id="owner", pipeline_factory=FakePipeline)
    processor.recv(frame())
    processor.configure("curls", auto_mode=False, show_debug=True)
    processor.recv(frame())
    snapshot = processor.snapshot()
    assert snapshot["summary"]["total_reps"] == 2
    assert snapshot["summary"]["exercises"] == ["curls", "squats"]
    assert processor.pipeline.show_debug
    assert snapshot["workout_id"] == "test-workout"
    assert processor.owner_id == "owner"
    assert processor.csv_bytes().startswith(b"exercise")
    processor.on_ended()


def test_snapshots_do_not_expose_mutable_inference_state(slots):
    processor = live.LiveVideoProcessor(pipeline_factory=FakePipeline)
    processor.recv(frame())
    snapshot = processor.snapshot()
    snapshot["summary"]["nested"]["values"].append(1)
    snapshot["feature_rows"][0]["nested"]["score"] = 0
    assert processor.snapshot()["summary"]["nested"]["values"] == [90]
    assert processor.snapshot()["feature_rows"][0]["nested"]["score"] == 90
    processor.on_ended()


@pytest.mark.parametrize("kind", ["exercise", "yoga"])
def test_inference_error_closes_resources_and_returns_input(kind, slots):
    processor = (live.LiveVideoProcessor(pipeline_factory=FakePipeline) if kind == "exercise"
                 else live.YogaVideoProcessor(detector_factory=FakeDetector))
    resource = processor.pipeline if kind == "exercise" else processor.detector
    resource.fail = True
    incoming = frame()
    assert processor.recv(incoming) is incoming
    assert processor.ended and processor.error
    assert slots.available and slots.released == 1
    processor.on_ended()
    assert slots.released == 1
    assert processor.recv(incoming) is incoming


def test_constructor_failure_returns_stream_slot(slots):
    def failing_factory(**kwargs):
        raise ValueError("Cannot initialize model")
    with pytest.raises(ValueError):
        live.LiveVideoProcessor(pipeline_factory=failing_factory)
    assert slots.available and slots.released == 1


def test_yoga_invalid_pose_closes_partially_created_detector(slots):
    detector = FakeDetector()
    with pytest.raises(ValueError):
        live.YogaVideoProcessor(pose_key="not_a_pose", detector_factory=lambda: detector)
    assert detector.closed == 1
    assert slots.available and slots.released == 1


def test_busy_processor_does_not_construct_a_second_model(slots):
    first = live.LiveVideoProcessor(pipeline_factory=FakePipeline)
    factory = Mock()
    with pytest.raises(RuntimeError, match="busy"):
        live.LiveVideoProcessor(pipeline_factory=factory)
    factory.assert_not_called()
    first.on_ended()


def test_yoga_latest_frame_and_snapshot_are_safe_after_end(slots, monkeypatch):
    detector = FakeDetector()
    now = iter([1.0, 1.1, 1.2])
    monkeypatch.setattr(live, "time", SimpleNamespace(monotonic=lambda: next(now)))
    processor = live.YogaVideoProcessor(detector_factory=lambda: detector)
    assert len(asyncio.run(processor.recv_queued([frame(1), frame(2)]))) == 1
    snapshot = processor.snapshot()
    assert snapshot["frame_count"] == 1
    assert snapshot["summary"]["exercises"] == ["mountain_pose"]
    snapshot["summary"]["exercises"].append("changed")
    assert processor.snapshot()["summary"]["exercises"] == ["mountain_pose"]
    processor.on_ended()
    incoming = frame()
    assert processor.recv(incoming) is incoming
    assert detector.closed == 1


def test_finalization_and_close_errors_still_release_slot_exactly_once(slots):
    processor = live.LiveVideoProcessor(pipeline_factory=FakePipeline)
    processor.pipeline.finalize = Mock(side_effect=RuntimeError("summary failed"))
    processor.pipeline.close = Mock(side_effect=RuntimeError("native close failed"))
    processor.on_ended()
    processor.on_ended()
    assert processor.ended and processor.error
    assert slots.available and slots.released == 1
    processor.pipeline.finalize.assert_called_once()
    processor.pipeline.close.assert_called_once()


def test_end_callback_waits_for_inflight_frame_then_freezes_state(slots):
    entered, release, finalized = threading.Event(), threading.Event(), threading.Event()

    class BlockingPipeline(FakePipeline):
        def process_frame(self, image, current_time):
            entered.set()
            assert release.wait(5), "Test did not release simulated inference"
            return super().process_frame(image, current_time)

        def finalize(self):
            finalized.set()
            return super().finalize()

    processor = live.LiveVideoProcessor(pipeline_factory=BlockingPipeline)
    receiver = threading.Thread(target=processor.recv, args=(frame(),))
    ending = threading.Thread(target=processor.on_ended)
    try:
        receiver.start()
        assert entered.wait(5)
        ending.start()
        assert not finalized.wait(0.05)
    finally:
        release.set()
        receiver.join(5)
        if ending.ident is not None:
            ending.join(5)
    assert not receiver.is_alive() and not ending.is_alive()
    assert finalized.is_set()
    assert processor.snapshot()["summary"]["total_reps"] == 1
    assert slots.available and slots.released == 1


def test_yoga_hold_seconds_exclude_invalid_preceding_frame_and_frame_gap(slots, monkeypatch):
    processor = live.YogaVideoProcessor(detector_factory=FakeDetector)
    now = iter([0.0, 0.1, 0.2, 2.0])
    monkeypatch.setattr(live, "time", SimpleNamespace(monotonic=lambda: next(now)))
    states = iter([False, True, True, True])
    tracker = SimpleNamespace(is_holding_correctly=False, alignment_score=0,
                              hold_duration_secs=0, active_feedback="", pose_completed=False)

    def update(*args, **kwargs):
        tracker.is_holding_correctly = next(states)
        tracker.alignment_score = 100 if tracker.is_holding_correctly else 0

    tracker.update = update
    processor.tracker = tracker
    for _ in range(4):
        processor.recv(frame())
    assert processor.snapshot()["summary"]["valid_hold_secs"] == 0.1
    processor.on_ended()
