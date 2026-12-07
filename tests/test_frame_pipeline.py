from unittest.mock import Mock, patch

import numpy as np
import pytest

from core.tracking.frame_pipeline import FramePipeline, _ml_score
from tests.tracking_helpers import Detector, LANDMARKS, cycle


@pytest.fixture
def pipeline():
    with patch("core.tracking.frame_pipeline.PoseDetector") as detector:
        detector.return_value.find_pose.side_effect = lambda img, **kwargs: img
        detector.return_value.find_position.return_value = LANDMARKS
        instance = FramePipeline("pushups", in_setup=False)
        instance.voice_muted = True
        yield instance
        instance.close()


def test_switch_keeps_one_workout_and_per_rep_exercise(pipeline):
    pipeline.session.record_rep("pushups", 80, 0.29, True)
    workout_id = pipeline.session.workout_id
    pipeline.set_exercise("curls")
    assert pipeline.tracker.key == "curls"
    assert pipeline.tracker.total_reps == 0
    assert pipeline.session.total_reps == 1
    assert pipeline.session.workout_id == workout_id
    pipeline.session.record_rep("curls", 90, 0.2, True)
    assert pipeline.get_summary()["exercises"] == ["curls", "pushups"]
    assert pipeline.get_summary()["total_reps"] == 2


def test_ml_cannot_turn_failed_posture_into_clean_rep(pipeline):
    cycle(pipeline.tracker, Detector("pushups", 130))
    pipeline.tracker.update = Mock()
    pipeline.ml_model = Mock(classes_=[0, 1])
    pipeline.ml_model.predict_proba.return_value = [[0, 1]]
    pipeline.process_frame(np.zeros((720, 1280, 3), dtype=np.uint8), current_time=5)
    summary = pipeline.get_summary()
    row = pipeline.session.feature_rows[-1]
    assert summary["total_reps"] == summary["bad_reps"] == 1
    assert summary["clean_reps"] == 0
    assert row["rep_label"] == "bad_rep"
    assert row["rep_score"] <= 45
    assert summary["avg_rep_score"] <= 45
    assert pipeline.tracker.rep_score <= 45


def test_good_final_score_labels_and_counters_agree(pipeline):
    cycle(pipeline.tracker, Detector("pushups", 175))
    pipeline.tracker.update = Mock()
    pipeline.process_frame(np.zeros((720, 1280, 3), dtype=np.uint8), current_time=5)
    assert pipeline.session.total_reps == pipeline.session.clean_reps == 1
    assert pipeline.session.feature_rows[-1]["rep_label"] == "good_rep"
    assert pipeline.session.feature_rows[-1]["rep_score"] == pytest.approx(pipeline.tracker.rep_score, abs=0.01)


def test_media_duration_independent_of_compute_time():
    with patch("core.tracking.frame_pipeline.PoseDetector") as detector:
        detector.return_value.find_pose.side_effect = lambda img, **kwargs: img
        detector.return_value.find_position.return_value = []
        pipeline = FramePipeline(video_mode=True, in_setup=False)
        try:
            for _ in range(60):
                pipeline.process_frame(np.zeros((20, 20, 3), dtype=np.uint8), src_fps=60)
            assert pipeline.finalize()["duration_secs"] == 1
            pipeline.session.advance_media(100)
            assert pipeline.get_summary()["duration_secs"] == 1
        finally:
            pipeline.close()
        detector.return_value.close.assert_called_once()


def test_finalization_ignores_further_frames(pipeline):
    result = pipeline.finalize()
    frame = np.zeros((20, 20, 3), dtype=np.uint8)
    assert pipeline.process_frame(frame) is frame
    assert pipeline.finalize() == result


def test_optional_model_does_not_impute_unobserved_symmetry_as_zero(pipeline):
    detector = Detector("pushups", 175)
    detector.results.pose_landmarks.landmark[14].visibility = 0
    cycle(pipeline.tracker, detector)
    model = Mock(classes_=[0, 1])
    assert _ml_score(model, pipeline.tracker) == -1
    model.predict_proba.assert_not_called()
    pipeline.tracker.update = Mock()
    pipeline.process_frame(np.zeros((20, 20, 3), dtype=np.uint8), current_time=5)
    assert pipeline.session.feature_rows[-1]["symmetry"] is None


def test_auto_mode_preserves_chosen_exercise_before_confident_classification(pipeline):
    pipeline.set_exercise("curls")
    pipeline.toggle_auto_mode()
    assert pipeline.classifier.exercise == "curls"
    pipeline.process_frame(np.zeros((20, 20, 3), dtype=np.uint8), current_time=5)
    assert pipeline.current_key == "curls"


def test_invalid_exercise_never_allocates_native_detector():
    with patch("core.tracking.frame_pipeline.PoseDetector") as detector:
        with pytest.raises(ValueError, match="Unknown exercise"):
            FramePipeline("not_an_exercise")
        detector.assert_not_called()


def test_partial_initialization_error_releases_detector():
    with patch("core.tracking.frame_pipeline.PoseDetector") as detector:
        with patch("core.tracking.frame_pipeline.VoiceCoach", side_effect=RuntimeError("voice failed")):
            with pytest.raises(RuntimeError, match="voice failed"):
                FramePipeline()
        detector.return_value.close.assert_called_once()


def test_finalization_error_cannot_skip_native_cleanup(pipeline):
    detector = pipeline.detector
    pipeline.finalize = Mock(side_effect=RuntimeError("summary failed"))
    with pytest.raises(RuntimeError, match="summary failed"):
        pipeline.close()
    pipeline.close()
    detector.close.assert_called_once()
