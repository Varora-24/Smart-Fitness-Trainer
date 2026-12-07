"""Desktop loop retry, source-clock and cleanup regressions; no database patch."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

import main


@pytest.fixture
def runtime(monkeypatch):
    args = SimpleNamespace(source="webcam", verbose=False, export=None)
    monkeypatch.setattr(main.argparse.ArgumentParser, "parse_args", lambda _: args)
    monkeypatch.setattr(main, "setup_logger", lambda _: None)
    capture = MagicMock()
    capture.isOpened.return_value = True
    capture.get.return_value = 24.0
    constructor = MagicMock(return_value=capture)
    monkeypatch.setattr(main.cv2, "VideoCapture", constructor)
    pipeline = MagicMock()
    pipeline.current_key = "squats"
    pipeline.finalize.return_value = {
        "total_reps": 3, "clean_reps": 2, "bad_reps": 1, "calories": 10.0,
        "duration_secs": 15.0, "avg_rep_score": 80.0, "reps_per_min": 4.0,
        "avg_symmetry": 90.0, "avg_form": 80.0, "exercises": ["squats"],
    }
    factory = MagicMock(return_value=pipeline)
    monkeypatch.setattr(main, "FramePipeline", factory)
    monkeypatch.setattr(main.cv2, "imshow", MagicMock())
    monkeypatch.setattr(main.cv2, "waitKey", MagicMock(return_value=255))
    destroyed = MagicMock()
    monkeypatch.setattr(main.cv2, "destroyAllWindows", destroyed)
    monkeypatch.setattr(main, "show_summary", MagicMock())
    return SimpleNamespace(args=args, capture=capture, constructor=constructor,
                           pipeline=pipeline, factory=factory, destroyed=destroyed)


def test_webcam_retry_counter_resets_after_success(runtime):
    image = np.zeros((8, 8, 3), dtype=np.uint8)
    runtime.capture.read.side_effect = [(False, None)] * 5 + [(True, image)] + [(False, None)] * 30
    main.main()
    assert runtime.capture.read.call_count == 36
    runtime.factory.assert_called_once_with(exercise_key="squats", in_setup=True, video_mode=False)
    runtime.pipeline.process_frame.assert_called_once_with(image, src_fps=30.0)
    runtime.capture.release.assert_called_once()
    runtime.pipeline.close.assert_called_once()
    runtime.destroyed.assert_called_once()


def test_file_source_exits_at_first_failed_read_and_uses_actual_fps(runtime):
    runtime.args.source = "workout.mp4"
    image = np.zeros((8, 8, 3), dtype=np.uint8)
    runtime.capture.read.side_effect = [(True, image), (False, None)]
    main.main()
    assert runtime.capture.read.call_count == 2
    runtime.factory.assert_called_once_with(exercise_key="squats", in_setup=False, video_mode=True)
    runtime.pipeline.process_frame.assert_called_once_with(image, src_fps=24.0)
    runtime.capture.release.assert_called_once()
    runtime.pipeline.close.assert_called_once()


@pytest.mark.parametrize("fps", [0, -1, float("nan"), float("inf"), 241])
def test_invalid_source_fps_fails_with_capture_cleanup(runtime, fps):
    runtime.args.source = "workout.mp4"
    runtime.capture.get.return_value = fps
    with pytest.raises(ValueError, match="FPS"):
        main.main()
    runtime.factory.assert_not_called()
    runtime.capture.release.assert_called_once()
    runtime.destroyed.assert_called_once()


def test_capture_open_failure_does_not_create_model(runtime):
    runtime.capture.isOpened.return_value = False
    main.main()
    runtime.factory.assert_not_called()
    runtime.capture.release.assert_called_once()
    runtime.destroyed.assert_called_once()


def test_inference_exception_closes_camera_model_and_windows(runtime):
    runtime.capture.read.return_value = (True, np.zeros((8, 8, 3), dtype=np.uint8))
    runtime.pipeline.process_frame.side_effect = RuntimeError("inference failed")
    with pytest.raises(RuntimeError, match="inference failed"):
        main.main()
    runtime.capture.release.assert_called_once()
    runtime.pipeline.close.assert_called_once()
    runtime.destroyed.assert_called_once()


def test_model_initialization_failure_releases_camera(runtime):
    runtime.factory.side_effect = RuntimeError("model failed")
    with pytest.raises(RuntimeError, match="model failed"):
        main.main()
    runtime.capture.release.assert_called_once()
    runtime.destroyed.assert_called_once()


def test_local_csv_export_is_explicit(runtime):
    runtime.capture.read.return_value = (False, None)
    runtime.args.source = "workout.mp4"
    runtime.args.export = "local-workout.csv"
    main.main()
    runtime.pipeline.session.export_csv.assert_called_once_with(path="local-workout.csv")
    assert not hasattr(main, "db")


def test_native_close_failure_still_destroys_windows(runtime):
    runtime.args.source = "workout.mp4"
    runtime.capture.read.return_value = (False, None)
    runtime.pipeline.close.side_effect = RuntimeError("native close failed")
    with pytest.raises(RuntimeError, match="native close failed"):
        main.main()
    runtime.capture.release.assert_called_once()
    runtime.destroyed.assert_called_once()
