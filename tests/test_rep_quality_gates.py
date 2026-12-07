import pytest

from core.tracking.exercises import ExerciseTracker
from tests.tracking_helpers import Detector, cycle, sample


def test_idle_time_does_not_make_a_rapid_rep_controlled():
    tracker, detector = ExerciseTracker("curls"), Detector("curls", 10)
    for index in range(301):
        sample(tracker, detector, index / 30, 170)
    for index, angle in enumerate([60] * 15 + [170] * 15, start=1):
        sample(tracker, detector, 10 + index / 100, angle)
    assert tracker.total_reps == 1
    assert tracker.last_rep_duration < 0.5
    assert "tempo" in tracker.last_rep_failed_gates
    assert not tracker.last_rep_was_clean


@pytest.mark.parametrize("fps", [10, 15, 30, 60])
def test_same_movement_quality_is_independent_of_sample_rate(fps):
    tracker = ExerciseTracker("curls")
    cycle(tracker, Detector("curls", 10), fps=fps, target=60)
    assert tracker.total_reps == tracker.clean_reps == 1
    assert tracker.rep_score > 95
    assert 2.6 < tracker.last_rep_duration < 3.1


def test_press_rom_scores_extension_instead_of_flexion():
    tracker = ExerciseTracker("shoulder_press")
    tracker._rep_min_angle = 80
    tracker._rep_max_angle = 140
    assert tracker._compute_rom_score() == 60
    tracker._rep_max_angle = 165
    assert tracker._compute_rom_score() == 100


def test_curl_compensation_fails_stability_gate():
    tracker, detector = ExerciseTracker("curls"), Detector("curls", 10)
    for index in range(121):
        now = index / 30
        angle = 170 if now < 1 else 60 if now < 2.5 else 170
        detector.posture_left = detector.posture_right = 10 if now < 1.5 else 40
        sample(tracker, detector, now, angle)
    assert tracker.total_reps == 1
    assert "stability" in tracker.last_rep_failed_gates
    assert "posture" in tracker.last_rep_failed_gates


def test_pause_after_partial_start_cannot_satisfy_movement_tempo():
    tracker, detector = ExerciseTracker("curls"), Detector("curls", 10)
    for index in range(61):
        sample(tracker, detector, index / 30, 170 if index < 30 else 160)
    for index in range(1, 301):
        sample(tracker, detector, 2 + index / 30, 160)
    for index in range(1, 11):
        sample(tracker, detector, 12 + index / 30, 160 - 100 * index / 10)
    for index in range(1, 11):
        sample(tracker, detector, 12 + 1 / 3 + index / 30, 60 + 110 * index / 10)
    assert tracker.total_reps == 1
    assert tracker.last_rep_duration > 10
    assert tracker.last_rep_moving_duration < tracker.cfg["min_duration_secs"]
    assert "tempo" in tracker.last_rep_failed_gates
    assert not tracker.last_rep_was_clean
