from unittest.mock import patch
import math

import pytest

from core.tracking.yoga_tracker import YogaPoseTracker, _compute_angle, _check_in_range
from tests.tracking_helpers import Detector


POSITIONS = {
    11: (560, 200), 12: (720, 200), 13: (540, 310), 14: (740, 310),
    15: (530, 420), 16: (750, 420), 23: (580, 360), 24: (700, 360),
    25: (575, 500), 26: (705, 500), 27: (570, 650), 28: (710, 650),
}
LANDMARKS = [[i, *POSITIONS.get(i, (100, 100))] for i in range(33)]


def test_valid_observed_hold_completes_after_required_media_duration():
    tracker, detector = YogaPoseTracker("mountain_pose"), Detector()
    for index in range(152):
        tracker.update(detector, None, LANDMARKS, draw=False, current_time=index / 10)
    assert tracker.is_holding_correctly
    assert tracker.pose_completed
    assert tracker.hold_duration_secs >= 15
    tracker.reset_completion()
    assert not tracker.pose_completed
    assert tracker.hold_duration_secs == 0


def test_one_completely_wrong_arm_cannot_be_averaged_away():
    tracker = YogaPoseTracker("mountain_pose")
    with patch("core.tracking.yoga_tracker._compute_angle", side_effect=[172.5, 172.5, 170, 170, 15, 180]):
        tracker.update(Detector(), None, LANDMARKS, draw=False, current_time=0)
    assert tracker.alignment_score > 75
    assert not tracker.is_holding_correctly
    assert tracker.hold_duration_secs == 0
    assert "right arm" in tracker.active_feedback


def test_hidden_required_joint_resets_hold_even_with_ideal_coordinates():
    tracker, detector = YogaPoseTracker("mountain_pose"), Detector()
    tracker.update(detector, None, LANDMARKS, draw=False, current_time=0)
    detector.results.pose_landmarks.landmark[25].visibility = 0
    tracker.update(detector, None, LANDMARKS, draw=False, current_time=0.1)
    assert not tracker.is_holding_correctly
    assert tracker.alignment_score == 0
    assert tracker.hold_duration_secs == 0


def test_large_timestamp_gap_cannot_complete_unobserved_hold():
    tracker, detector = YogaPoseTracker("mountain_pose"), Detector()
    tracker.update(detector, None, LANDMARKS, draw=False, current_time=0)
    tracker.update(detector, None, LANDMARKS, draw=False, current_time=20)
    assert not tracker.pose_completed
    assert tracker.hold_duration_secs == 0


def test_empty_pose_resets_hold():
    tracker, detector = YogaPoseTracker("mountain_pose"), Detector()
    tracker.update(detector, None, LANDMARKS, draw=False, current_time=0)
    tracker.update(detector, None, [], draw=False, current_time=0.1)
    assert not tracker.is_holding_correctly
    assert tracker.hold_duration_secs == 0


def test_compute_angle_and_missing_geometry():
    assert 165 <= _compute_angle(LANDMARKS, 23, 25, 27) <= 180
    assert math.isnan(_compute_angle([], 23, 25, 27))
    assert _check_in_range(0, 0, 30)[0]
    assert not _check_in_range(float("nan"), 0, 30)[0]


def test_unknown_pose_rejected():
    with pytest.raises(ValueError):
        YogaPoseTracker("not_a_pose")
