import pytest

from core.tracking.exercises import ExerciseTracker
from tests.tracking_helpers import Detector, cycle, sample


@pytest.mark.parametrize("exercise,start,target,posture", [
    ("squats", 170, 90, 140), ("pushups", 170, 75, 175),
    ("curls", 170, 60, 10), ("lunges", 170, 90, 140),
    ("shoulder_press", 90, 170, 150),
])
def test_full_observed_cycle_counts_once(exercise, start, target, posture):
    tracker = ExerciseTracker(exercise)
    cycle(tracker, Detector(exercise, posture), start=start, target=target)
    assert tracker.total_reps == 1
    assert tracker.clean_reps == 1, tracker.last_rep_failed_gates
    assert tracker.bad_reps == 0
    assert tracker.last_rep_rom_score == 100
    assert tracker.last_rep_duration >= tracker.cfg["min_duration_secs"]


def test_bad_posture_cannot_be_clean_even_when_constant():
    tracker = ExerciseTracker("pushups")
    cycle(tracker, Detector("pushups", 130))
    assert tracker.total_reps == tracker.bad_reps == 1
    assert tracker.clean_reps == 0
    assert "posture" in tracker.last_rep_failed_gates
    assert tracker.rep_score <= 45
    assert tracker.apply_final_score(100) <= 45
    assert tracker.get_feature_rows()[-1]["rep_label"] == "bad_rep"


def test_feature_rows_are_independent_and_final_labels_agree():
    tracker = ExerciseTracker("curls")
    cycle(tracker, Detector("curls", 10), target=60)
    rows = tracker.get_feature_rows()
    rows[-1]["rep_score"] = -10
    assert tracker.get_feature_rows()[-1]["rep_score"] > 0
    assert tracker.apply_final_score(45) == 45
    assert tracker.clean_reps == 0 and tracker.bad_reps == 1
    assert tracker.avg_rep_score == 45
    assert tracker.get_feature_rows()[-1]["rep_label"] == "bad_rep"


def test_lunge_tracks_front_knee_without_symmetry_penalty():
    tracker = ExerciseTracker("lunges")
    cycle(tracker, Detector("lunges", 140), target=90, right_fixed=170)
    assert tracker.total_reps == tracker.clean_reps == 1
    assert tracker.last_rep_min_angle < 100
    assert not tracker.symmetry_available
    assert not tracker.is_asymmetric


def test_occluded_posture_joints_block_quality_evaluation():
    tracker, detector = ExerciseTracker("curls"), Detector("curls", 10)
    for index in (23, 24):
        detector.results.pose_landmarks.landmark[index].visibility = 0
    sample(tracker, detector, 0, 170)
    assert tracker.low_visibility
    assert not tracker._check_visibility(detector)


def test_single_visible_side_has_no_measured_symmetry():
    tracker, detector = ExerciseTracker("curls"), Detector("curls", 10)
    detector.results.pose_landmarks.landmark[14].visibility = 0
    cycle(tracker, detector, target=60)
    assert tracker.total_reps == tracker.clean_reps == 1
    assert not tracker.symmetry_available
    assert not tracker.is_asymmetric
    assert tracker.get_feature_rows()[-1]["symmetry"] is None


def test_missing_motion_cannot_complete_rep_on_return():
    tracker, detector = ExerciseTracker("curls"), Detector("curls", 10)
    for index, angle in enumerate([170] * 5 + [60] * 5):
        sample(tracker, detector, index / 20, angle)
    tracker.mark_missing(0.5)
    sample(tracker, detector, 0.6, 170)
    assert tracker.total_reps == 0


def test_long_frame_gap_invalidates_motion():
    tracker, detector = ExerciseTracker("curls"), Detector("curls", 10)
    sample(tracker, detector, 0, 170)
    sample(tracker, detector, 0.1, 60)
    sample(tracker, detector, 2, 170)
    assert tracker.total_reps == 0


def test_unknown_exercise_is_rejected():
    with pytest.raises(ValueError):
        ExerciseTracker("invalid")


def test_different_visible_limbs_cannot_bridge_one_rep():
    tracker, detector = ExerciseTracker("curls"), Detector("curls", 10)
    for index, angle in enumerate([170] * 5 + [60] * 20):
        sample(tracker, detector, index / 30, angle)
    # The far arm is straight; losing the curled arm must not manufacture a return.
    detector.results.pose_landmarks.landmark[13].visibility = 0
    for index in range(25, 45):
        sample(tracker, detector, index / 30, 60, 170)
    assert tracker.total_reps == 0


def test_feature_gate_history_is_independent_of_export_mutations():
    tracker = ExerciseTracker("pushups")
    cycle(tracker, Detector("pushups", 130))
    rows = tracker.get_feature_rows()
    rows[-1]["failed_gates"].clear()
    assert "posture" in tracker.get_feature_rows()[-1]["failed_gates"]
