"""Exercise the actual upload service with bounded fake native resources."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import threading
import sys

import numpy as np
import pytest

from core.video_analysis import (
    analyze_video, VideoLimits, VideoAnalysisError, AnalysisBusyError, AnalysisCancelled,
    analyze_video_isolated,
)


class FakeCapture:
    def __init__(self, frames, metadata):
        self.frames = iter(frames)
        self.metadata = metadata
        self.released = False

    def isOpened(self):
        return True

    def get(self, key):
        return self.metadata[key]

    def read(self):
        value = next(self.frames, None)
        return (value is not None, value)

    def release(self):
        self.released = True


class FakeWriter:
    def __init__(self, path, fps, opened=True):
        self.path = Path(path)
        self.fps = fps
        self.opened = opened
        self.count = 0
        self.released = False

    def isOpened(self):
        return self.opened

    def write(self, frame):
        self.count += 1

    def release(self):
        self.released = True
        if self.opened:
            self.path.write_bytes(b"encoded-video")


class Backend:
    CAP_PROP_FPS, CAP_PROP_FRAME_WIDTH, CAP_PROP_FRAME_HEIGHT, CAP_PROP_FRAME_COUNT = range(4)

    def __init__(self, count=60, fps=60, reported_count=None):
        self.capture = FakeCapture(
            [np.zeros((8, 8, 3), dtype=np.uint8) for _ in range(count)],
            {0: fps, 1: 8, 2: 8, 3: count if reported_count is None else reported_count},
        )
        self.writer = None
        self.writer_opened = True
        self.paths = []

    def VideoCapture(self, path):
        self.paths.append(Path(path))
        return self.capture

    def VideoWriter_fourcc(self, *args):
        return 0

    def VideoWriter(self, path, codec, fps, size):
        self.paths.append(Path(path))
        self.writer = FakeWriter(path, fps, self.writer_opened)
        return self.writer


class Pipeline:
    def __init__(self, **kwargs):
        self.session = SimpleNamespace(feature_rows=[{"rep_score": 80, "rep_label": "good_rep"}])
        self.detector = SimpleNamespace(
            lm_list=[[i, i, i] for i in range(33)],
            results=SimpleNamespace(pose_landmarks=SimpleNamespace(
                landmark=[SimpleNamespace(visibility=1.0) for _ in range(33)])),
        )
        self.closed = False
        self.count = 0

    def process_frame(self, frame, src_fps):
        self.count += 1
        return frame

    def finalize(self):
        return {"total_reps": 2, "duration_secs": 999, "reps_per_min": 0, "calories": 1.0}

    def close(self):
        self.closed = True


def run_service(backend, pipeline=None, **kwargs):
    pipeline = pipeline or Pipeline()
    return analyze_video(b"upload", "curls", cv_backend=backend,
                         pipeline_factory=lambda **kw: pipeline,
                         classify_samples=lambda samples: (None, 0.1), **kwargs)


def test_source_fps_and_media_duration_are_preserved():
    backend, pipeline = Backend(count=120, fps=60), Pipeline()
    result = run_service(backend, pipeline)
    assert backend.writer.fps == 60
    assert backend.writer.count == 120
    assert result.summary["duration_secs"] == 2
    assert result.summary["reps_per_min"] == 60
    assert result.feature_rows == pipeline.session.feature_rows
    assert result.annotated_video == b"encoded-video"
    assert backend.capture.released and backend.writer.released and pipeline.closed
    assert all(not path.exists() for path in backend.paths)


@pytest.mark.parametrize("fps", [float("nan"), float("inf"), 0, -1, 121])
def test_invalid_fps_rejected_before_inference(fps):
    backend = Backend(fps=fps)
    pipeline = Pipeline()
    with pytest.raises(VideoAnalysisError, match="frame rate"):
        run_service(backend, pipeline)
    assert backend.capture.released
    assert backend.writer is None
    assert pipeline.count == 0


def test_decoded_duration_checked_even_when_metadata_understates_frames():
    backend = Backend(count=31, fps=30, reported_count=1)
    pipeline = Pipeline()
    with pytest.raises(VideoAnalysisError, match="Decoded video"):
        run_service(backend, pipeline, limits=replace(VideoLimits(), max_seconds=1))
    assert pipeline.count == 30
    assert pipeline.closed and backend.capture.released and backend.writer.released
    assert all(not path.exists() for path in backend.paths)


def test_malicious_dimensions_rejected_before_model_creation():
    backend = Backend()
    backend.capture.metadata[1] = 100_000
    with pytest.raises(VideoAnalysisError, match="dimensions"):
        run_service(backend)
    assert backend.capture.released and backend.writer is None


def test_inference_failure_releases_native_handles_and_temp_files():
    backend, pipeline = Backend(), Pipeline()
    pipeline.process_frame = lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("inference failed"))
    with pytest.raises(RuntimeError, match="inference failed"):
        run_service(backend, pipeline)
    assert pipeline.closed and backend.capture.released and backend.writer.released
    assert all(not path.exists() for path in backend.paths)


def test_failed_encoder_releases_everything():
    backend, pipeline = Backend(), Pipeline()
    backend.writer_opened = False
    with pytest.raises(VideoAnalysisError, match="annotated video"):
        run_service(backend, pipeline)
    assert pipeline.closed and backend.capture.released and backend.writer.released


def test_cancellation_and_deadline_release_slot():
    backend, slots = Backend(), threading.BoundedSemaphore(1)
    with pytest.raises(AnalysisCancelled):
        run_service(backend, cancelled=lambda: True, slots=slots)
    assert slots.acquire(blocking=False)
    slots.release()
    times = iter([0.0, 301.0])
    with pytest.raises(VideoAnalysisError, match="timed out"):
        run_service(Backend(), clock=lambda: next(times), slots=slots)
    assert slots.acquire(blocking=False)
    slots.release()


def test_bounded_concurrent_admission_does_not_open_video():
    slots = threading.BoundedSemaphore(1)
    slots.acquire()
    backend = Backend()
    try:
        with pytest.raises(AnalysisBusyError):
            run_service(backend, slots=slots)
        assert backend.paths == []
    finally:
        slots.release()


def test_file_size_rejected_before_opening_capture():
    backend = Backend()
    with pytest.raises(VideoAnalysisError, match="100 MB"):
        run_service(backend, limits=replace(VideoLimits(), max_bytes=2))
    assert backend.paths == []


def test_yoga_valid_detected_and_continuous_times_use_media_timeline(monkeypatch):
    import core.video_analysis as service
    monkeypatch.setattr(service, "_letterbox", lambda frame: frame)
    backend = Backend(count=10, fps=2)
    detector = SimpleNamespace(closed=False)
    detector.find_pose = lambda image, **kwargs: image
    detector.find_position = lambda image, **kwargs: [[0, 1, 1]]
    detector.close = lambda: setattr(detector, "closed", True)
    times = []

    class Yoga:
        def update(self, detector, image, landmarks, draw, current_time):
            times.append(current_time)
            # Eight detected frames have low alignment; two contiguous frames qualify.
            self.is_holding_correctly = len(times) in (4, 5)
            self.alignment_score = 100 if self.is_holding_correctly else 20

    result = analyze_video(b"upload", "mountain_pose", is_yoga=True, cv_backend=backend,
                           detector_factory=lambda **kw: detector, yoga_factory=lambda key: Yoga())
    assert result.summary["duration_secs"] == 5
    assert result.summary["detected_secs"] == 5
    assert result.summary["hold_secs"] == 1
    assert result.summary["longest_hold_secs"] == 1
    assert result.summary["pose_completed"] is False
    assert result.summary["calories"] == 0
    assert times == [i / 2 for i in range(10)]
    assert detector.closed and backend.writer.released and backend.capture.released
    assert all(not path.exists() for path in backend.paths)


def test_classifier_consumes_distinct_stored_landmarks():
    backend = Backend(count=100, fps=30)
    pipeline = Pipeline()
    def process(frame, src_fps):
        pipeline.detector.lm_list[0][1] += 1
        return frame
    pipeline.process_frame = process
    captured = []
    result = analyze_video(b"upload", "curls", cv_backend=backend,
                           pipeline_factory=lambda **kw: pipeline,
                           classify_samples=lambda samples: (captured.extend(samples) or "curls", 0.8))
    assert len(captured) == 100
    assert captured[0][0][1] == 1
    assert captured[-1][0][1] == 100
    assert result.detected_exercise == "curls"


def test_native_encoder_preserves_sixty_fps_playback(tmp_path):
    import cv2
    source = tmp_path / "source.mp4"
    encoder = cv2.VideoWriter(str(source), cv2.VideoWriter_fourcc(*"mp4v"), 60, (64, 48))
    assert encoder.isOpened()
    try:
        for _ in range(12):
            encoder.write(np.zeros((48, 64, 3), dtype=np.uint8))
    finally:
        encoder.release()
    pipeline = Pipeline()
    pipeline.process_frame = lambda frame, src_fps: np.zeros((720, 1280, 3), dtype=np.uint8)
    result = analyze_video(source.read_bytes(), "curls", pipeline_factory=lambda **kw: pipeline,
                           classify_samples=lambda samples: (None, 0))
    output = tmp_path / "output.mp4"
    output.write_bytes(result.annotated_video)
    decoder = cv2.VideoCapture(str(output))
    try:
        assert decoder.isOpened()
        assert decoder.get(cv2.CAP_PROP_FPS) == pytest.approx(60)
        assert decoder.get(cv2.CAP_PROP_FRAME_COUNT) == 12
        assert result.summary["duration_secs"] == pytest.approx(0.2)
    finally:
        decoder.release()


def test_spawned_worker_result_and_parent_temp_cleanup(monkeypatch, tmp_path):
    import core.video_analysis as service
    monkeypatch.setattr(service.tempfile, "tempdir", str(tmp_path))
    result = analyze_video_isolated(
        b"upload", "curls", worker_command=[sys.executable, "-m", "tests.video_worker_fixture", "success"],
        limits=replace(VideoLimits(), max_wall_seconds=10),
    )
    assert result.annotated_video == b"worker-encoded-output"
    assert result.exercise == "curls" and result.frame_count == 30
    assert list(tmp_path.iterdir()) == []


def test_stuck_native_worker_is_killed_and_slot_and_files_released(monkeypatch, tmp_path):
    import core.video_analysis as service
    monkeypatch.setattr(service.tempfile, "tempdir", str(tmp_path))
    seen = []
    slots = threading.BoundedSemaphore(1)
    with pytest.raises(VideoAnalysisError, match="timed out"):
        analyze_video_isolated(
            b"upload", "curls", worker_command=[sys.executable, "-m", "tests.video_worker_fixture", "block"],
            limits=replace(VideoLimits(), max_wall_seconds=3), slots=slots,
            progress=lambda fraction, count: seen.append(count),
        )
    assert -1 in seen  # The worker entered its simulated blocking native operation.
    assert slots.acquire(blocking=False)
    slots.release()
    assert list(tmp_path.iterdir()) == []


def test_cancelling_spawned_worker_cleans_up(monkeypatch, tmp_path):
    import core.video_analysis as service
    monkeypatch.setattr(service.tempfile, "tempdir", str(tmp_path))
    seen = []
    with pytest.raises(AnalysisCancelled):
        analyze_video_isolated(
            b"upload", "curls", worker_command=[sys.executable, "-m", "tests.video_worker_fixture", "block"],
            progress=lambda fraction, count: seen.append(count),
            cancelled=lambda: bool(seen),
        )
    assert -1 in seen
    assert list(tmp_path.iterdir()) == []


def test_standalone_worker_does_not_reexecute_streamlit_main(monkeypatch, tmp_path):
    import core.video_analysis as service
    monkeypatch.setattr(service.tempfile, "tempdir", str(tmp_path))
    fake_page = tmp_path / "page_that_must_not_run.py"
    fake_page.write_text("raise RuntimeError('Streamlit page replayed')", encoding="utf-8")
    monkeypatch.setattr(sys.modules["__main__"], "__file__", str(fake_page))
    result = analyze_video_isolated(
        b"upload", "curls", limits=replace(VideoLimits(), max_wall_seconds=10),
        worker_command=[sys.executable, "-m", "tests.video_worker_fixture", "success"],
    )
    assert result.annotated_video == b"worker-encoded-output"
    assert list(tmp_path.iterdir()) == [fake_page]


def test_production_worker_reports_bad_video_and_removes_files(monkeypatch, tmp_path):
    import core.video_analysis as service
    monkeypatch.setattr(service.tempfile, "tempdir", str(tmp_path))
    with pytest.raises(VideoAnalysisError, match="could not be decoded"):
        analyze_video_isolated(b"invalid-video", "curls",
                               limits=replace(VideoLimits(), max_wall_seconds=10))
    assert list(tmp_path.iterdir()) == []


def test_production_yoga_worker_analyzes_clip_with_no_pose(tmp_path):
    import cv2
    source = tmp_path / "blank.mp4"
    encoder = cv2.VideoWriter(str(source), cv2.VideoWriter_fourcc(*"mp4v"), 30, (64, 48))
    assert encoder.isOpened()
    try:
        for _ in range(3):
            encoder.write(np.zeros((48, 64, 3), dtype=np.uint8))
    finally:
        encoder.release()
    result = analyze_video_isolated(
        source.read_bytes(), "mountain_pose", is_yoga=True,
        limits=replace(VideoLimits(), max_wall_seconds=30),
    )
    assert result.frame_count == 3
    assert result.summary["duration_secs"] == pytest.approx(0.1)
    assert result.summary["hold_secs"] == 0
    assert result.summary["pose_completed"] is False
    assert result.summary["calories"] == 0
    assert result.annotated_video
