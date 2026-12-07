"""Bounded, UI-independent analysis of uploaded workout videos.

No database or Streamlit calls run here. The caller keeps the returned result
in its own authenticated session and persists it on the script thread.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import logging
import math
import os
import subprocess
import sys
from pathlib import Path
import tempfile
import threading
import time
from typing import Callable, cast
import uuid

from core.utils.config import (
    EXERCISE_CONFIG, YOGA_POSE_CONFIG, LANDMARK_VISIBILITY_THRESHOLD,
    TRACKING_GAP_SECONDS,
)

logger = logging.getLogger(__name__)
_ANALYSIS_SLOTS = threading.BoundedSemaphore(2)


class VideoAnalysisError(ValueError):
    """The upload cannot be analyzed within the supported limits."""


class AnalysisBusyError(VideoAnalysisError):
    """All analysis slots in this process are in use."""


class AnalysisCancelled(VideoAnalysisError):
    """The caller cancelled an analysis between processing operations."""


@dataclass(frozen=True)
class VideoLimits:
    max_bytes: int = 100 * 1024 * 1024
    max_seconds: float = 90.0
    max_fps: float = 120.0
    max_frames: int = 10_800
    max_dimension: int = 4096
    max_pixels: int = 4096 * 2160
    max_wall_seconds: float = 300.0
    max_output_bytes: int = 120 * 1024 * 1024


@dataclass
class AnalysisResult:
    exercise: str
    is_yoga: bool
    summary: dict
    feature_rows: list[dict]
    yoga_scores: list[dict]
    annotated_video: bytes
    frame_count: int
    source_fps: float
    processing_seconds: float
    detected_exercise: str | None = None
    detection_confidence: float = 0.0
    workout_id: str = field(default_factory=lambda: str(uuid.uuid4()))


def _default_pipeline_factory(**kwargs):
    from core.tracking.frame_pipeline import FramePipeline
    return FramePipeline(**kwargs)


def _default_detector_factory(**kwargs):
    from core.tracking.pose_module import PoseDetector
    return PoseDetector(**kwargs)


def _default_yoga_factory(key):
    from core.tracking.yoga_tracker import YogaPoseTracker
    return YogaPoseTracker(key)


def _default_classify(samples):
    from core.tracking.exercise_classifier import ExerciseClassifier
    return ExerciseClassifier().classify_samples(samples)


def _letterbox(frame, width=1280, height=720):
    import cv2
    import numpy as np
    source_h, source_w = frame.shape[:2]
    scale = min(width / source_w, height / source_h)
    new_w, new_h = max(1, round(source_w * scale)), max(1, round(source_h * scale))
    output = np.zeros((height, width, 3), dtype=np.uint8)
    x, y = (width - new_w) // 2, (height - new_h) // 2
    output[y:y + new_h, x:x + new_w] = cv2.resize(frame, (new_w, new_h))
    return output


def _validate_dimensions(width, height, limits):
    if (not math.isfinite(width) or not math.isfinite(height)
            or width < 1 or height < 1
            or width > limits.max_dimension or height > limits.max_dimension
            or width * height > limits.max_pixels):
        raise VideoAnalysisError("Video dimensions are invalid or exceed the 4K input limit.")


def _reliable_classifier_pose(detector):
    pose = getattr(getattr(detector, "results", None), "pose_landmarks", None)
    points = getattr(pose, "landmark", []) if pose else []
    required = (11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28)
    return all(index < len(points)
               and math.isfinite(float(getattr(points[index], "visibility", 0)))
               and points[index].visibility >= LANDMARK_VISIBILITY_THRESHOLD
               for index in required)


def analyze_video(
    video: bytes,
    exercise: str,
    *,
    is_yoga: bool = False,
    progress: Callable[[float, int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    limits: VideoLimits | None = None,
    cv_backend=None,
    pipeline_factory=None,
    detector_factory=None,
    yoga_factory=None,
    classify_samples=None,
    clock=time.monotonic,
    slots=None,
    work_directory: str | Path | None = None,
) -> AnalysisResult:
    """Analyze one clip, retaining only compact metrics and encoded output.

    Metadata is checked before inference; decoded frames are checked again so
    dishonest frame counts cannot bypass the duration/frame budget. Cancellation
    and wall-time limits are cooperative between native decode/inference calls.
    Native handles, temp files, and the process slot are released on every exit,
    including Streamlit rerun/stop exceptions (which inherit BaseException).
    """
    limits = limits or VideoLimits()
    configuration = YOGA_POSE_CONFIG if is_yoga else EXERCISE_CONFIG
    if exercise not in configuration:
        raise VideoAnalysisError("Choose a supported exercise or yoga pose.")
    if not video or len(video) > limits.max_bytes:
        raise VideoAnalysisError("Upload a nonempty video no larger than 100 MB.")
    slots = slots if slots is not None else _ANALYSIS_SLOTS
    if not slots.acquire(blocking=False):
        raise AnalysisBusyError("Video analysis is busy. Please try again shortly.")

    capture = writer = pipeline = detector = None
    started = clock()
    try:
        if cv_backend is None:
            import cv2 as cv_backend
        with tempfile.TemporaryDirectory(prefix="smarttrainer-analysis-", dir=work_directory) as directory:
            source_path = Path(directory) / "input.mp4"
            output_path = Path(directory) / "annotated.mp4"
            source_path.write_bytes(video)
            try:
                capture = cv_backend.VideoCapture(str(source_path))
                if not capture.isOpened():
                    raise VideoAnalysisError("The uploaded file could not be decoded as a video.")
                fps = float(capture.get(cv_backend.CAP_PROP_FPS))
                if not math.isfinite(fps) or not 1.0 <= fps <= limits.max_fps:
                    raise VideoAnalysisError("Video frame rate must be between 1 and 120 FPS.")
                width = float(capture.get(cv_backend.CAP_PROP_FRAME_WIDTH))
                height = float(capture.get(cv_backend.CAP_PROP_FRAME_HEIGHT))
                _validate_dimensions(width, height, limits)
                reported_count = float(capture.get(cv_backend.CAP_PROP_FRAME_COUNT))
                if not math.isfinite(reported_count) or reported_count < 0:
                    raise VideoAnalysisError("Video frame-count metadata is invalid.")
                if reported_count > limits.max_frames or reported_count / fps > limits.max_seconds:
                    raise VideoAnalysisError("Video exceeds the 90-second processing limit.")

                if is_yoga:
                    detector = (detector_factory or _default_detector_factory)(video_mode=True)
                    yoga = (yoga_factory or _default_yoga_factory)(exercise)
                else:
                    pipeline = (pipeline_factory or _default_pipeline_factory)(
                        exercise_key=exercise, in_setup=False, video_mode=True,
                    )
                    pipeline.voice_muted = True

                writer = cv_backend.VideoWriter(
                    str(output_path), cv_backend.VideoWriter_fourcc(*"mp4v"),
                    fps, (1280, 720),
                )
                if not writer.isOpened():
                    raise VideoAnalysisError("Could not create the annotated video. Please retry.")

                count = valid_count = detected_count = streak_count = longest_streak = 0
                scores, samples = [], []
                score_sum = 0.0
                while True:
                    if cancelled and cancelled():
                        raise AnalysisCancelled("Video analysis cancelled.")
                    if clock() - started > limits.max_wall_seconds:
                        raise VideoAnalysisError("Analysis timed out. Try a shorter or lower-resolution clip.")
                    ok, frame = capture.read()
                    if not ok:
                        break
                    count += 1
                    if count > limits.max_frames or count / fps > limits.max_seconds + 1e-9:
                        raise VideoAnalysisError("Decoded video exceeds the 90-second processing limit.")
                    if frame is None or len(frame.shape) != 3 or frame.shape[2] != 3:
                        raise VideoAnalysisError("Video contains an invalid decoded frame.")
                    _validate_dimensions(frame.shape[1], frame.shape[0], limits)
                    media_time = (count - 1) / fps
                    if is_yoga:
                        assert detector is not None
                        image = detector.find_pose(
                            _letterbox(frame), draw=False, timestamp_ms=int(media_time * 1000),
                        )
                        landmarks = detector.find_position(image, draw=False)
                        yoga.update(detector, image, landmarks, draw=True, current_time=media_time)
                        score = float(yoga.alignment_score)
                        detected = bool(landmarks)
                        valid = bool(yoga.is_holding_correctly)
                        detected_count += int(detected)
                        valid_count += int(valid)
                        # Sparse samples cannot establish an uninterrupted hold
                        # across a gap the live tracker would also reject.
                        if valid:
                            streak_count = streak_count + 1 if 1 / fps <= TRACKING_GAP_SECONDS else 1
                        else:
                            streak_count = 0
                        longest_streak = max(longest_streak, streak_count)
                        if detected:
                            score_sum += score
                        scores.append({"time_s": media_time, "score": score,
                                       "valid": valid, "detected": detected})
                        annotated = image
                    else:
                        assert pipeline is not None
                        annotated = pipeline.process_frame(frame, src_fps=fps)
                        if (count <= 360 and pipeline.detector.lm_list
                                and _reliable_classifier_pose(pipeline.detector)):
                            samples.append([list(point) for point in pipeline.detector.lm_list])
                    writer.write(annotated)
                    if count % 30 == 0:
                        if output_path.exists() and output_path.stat().st_size > limits.max_output_bytes:
                            raise VideoAnalysisError("Annotated output is too large. Try a shorter clip.")
                        if progress:
                            denominator = reported_count or min(limits.max_frames, limits.max_seconds * fps)
                            progress(min(count / max(denominator, 1), 1.0), count)

                if not count:
                    raise VideoAnalysisError("No readable video frames were found.")
                duration = count / fps
                if is_yoga:
                    avg_alignment = round(score_sum / detected_count, 1) if detected_count else 0.0
                    summary = {
                        "workout_type": "yoga", "total_reps": 0, "clean_reps": 0,
                        "bad_reps": 0, "calories": 0.0, "duration_secs": round(duration, 3),
                        "detected_secs": round(detected_count / fps, 3),
                        "hold_secs": round(valid_count / fps, 3),
                        "longest_hold_secs": round(longest_streak / fps, 3),
                        "pose_completed": longest_streak / fps >= cast(float, configuration[exercise]["min_hold_secs"]),
                        "avg_alignment": avg_alignment, "avg_rep_score": avg_alignment,
                    }
                    features, detected_exercise, confidence = [], None, 0.0
                else:
                    assert pipeline is not None
                    summary = pipeline.finalize()
                    # Public summary metrics use source time even on slow servers.
                    summary.update({"workout_type": "rep", "duration_secs": round(duration, 3),
                                    "reps_per_min": round(summary.get("total_reps", 0) * 60 / duration, 1)})
                    features = pipeline.session.feature_rows
                    detected_exercise, confidence = (classify_samples or _default_classify)(samples)
                writer.release()
                writer = None
                if not output_path.exists() or not output_path.stat().st_size:
                    raise VideoAnalysisError("The video encoder produced no output. Please retry.")
                if output_path.stat().st_size > limits.max_output_bytes:
                    raise VideoAnalysisError("Annotated output is too large. Try a shorter clip.")
                output = output_path.read_bytes()
                return AnalysisResult(
                    exercise=exercise, is_yoga=is_yoga, summary=summary,
                    feature_rows=features, yoga_scores=scores, annotated_video=output,
                    frame_count=count, source_fps=fps, processing_seconds=round(clock() - started, 3),
                    detected_exercise=detected_exercise, detection_confidence=confidence,
                    workout_id=str(summary.get("workout_id") or uuid.uuid4()),
                )
            finally:
                # Release native file handles before TemporaryDirectory removes files (Windows).
                for resource, operation in ((writer, "release"), (capture, "release"),
                                            (pipeline, "close"), (detector, "close")):
                    if resource is not None:
                        try:
                            getattr(resource, operation)()
                        except Exception:
                            logger.exception("Could not release video analysis resource")
    finally:
        slots.release()



def analyze_video_isolated(
    video: bytes,
    exercise: str,
    *,
    is_yoga: bool = False,
    progress: Callable[[float, int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    limits: VideoLimits | None = None,
    worker_command: list[str] | None = None,
    slots=None,
) -> AnalysisResult:
    """Analyze in a standalone subprocess with a parent-enforced hard deadline.

    A module entry point avoids multiprocessing's replay of Streamlit's current
    __main__ page. Parent-owned files are removed only after the worker exits or
    is killed. Progress is a single atomically replaced small JSON file; encoded
    video and final results use bounded files, so pipes cannot block shutdown.
    """
    limits = limits or VideoLimits()
    if exercise not in (YOGA_POSE_CONFIG if is_yoga else EXERCISE_CONFIG):
        raise VideoAnalysisError("Choose a supported exercise or yoga pose.")
    if not video or len(video) > limits.max_bytes:
        raise VideoAnalysisError("Upload a nonempty video no larger than 100 MB.")
    slots = slots if slots is not None else _ANALYSIS_SLOTS
    if not slots.acquire(blocking=False):
        raise AnalysisBusyError("Video analysis is busy. Please try again shortly.")
    worker = None
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="smarttrainer-worker-") as folder:
            directory = Path(folder)
            source = directory / "upload.mp4"
            source.write_bytes(video)
            job = directory / "job.json"
            job.write_text(json.dumps({
                "input_path": str(source), "directory": str(directory),
                "exercise": exercise, "is_yoga": is_yoga, "limits": asdict(limits),
            }), encoding="utf-8")
            command = worker_command or [sys.executable, "-m", "core.video_worker"]
            try:
                worker = subprocess.Popen(
                    [*command, str(job)], cwd=str(Path(__file__).resolve().parents[1]),
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
                )
                last_progress = None
                while worker.poll() is None:
                    if cancelled and cancelled():
                        raise AnalysisCancelled("Video analysis cancelled.")
                    if time.monotonic() - started >= limits.max_wall_seconds:
                        raise VideoAnalysisError("Analysis timed out. Try a shorter or lower-resolution clip.")
                    progress_file = directory / "progress.json"
                    if progress and progress_file.exists() and progress_file.stat().st_size <= 1024:
                        update = json.loads(progress_file.read_text(encoding="utf-8"))
                        if update != last_progress:
                            progress(float(update["fraction"]), int(update["count"]))
                            last_progress = update
                    for output in directory.rglob("*.mp4"):
                        try:
                            if (output.name in {"annotated.mp4", "output.mp4"}
                                    and output.stat().st_size > limits.max_output_bytes):
                                raise VideoAnalysisError("Annotated output is too large. Try a shorter clip.")
                        except FileNotFoundError:
                            pass  # The child may have removed its intermediate file.
                    try:
                        worker.wait(timeout=0.1)
                    except subprocess.TimeoutExpired:
                        pass
                if time.monotonic() - started >= limits.max_wall_seconds:
                    raise VideoAnalysisError("Analysis timed out. Try a shorter or lower-resolution clip.")
                error_file, result_file = directory / "error.json", directory / "result.json"
                if error_file.exists():
                    if error_file.stat().st_size > 4096:
                        raise VideoAnalysisError("Analysis failed. Try another clip.")
                    raise VideoAnalysisError(json.loads(error_file.read_text(encoding="utf-8"))["error"])
                output = directory / "output.mp4"
                if (worker.returncode != 0 or not result_file.exists() or not output.exists()
                        or result_file.stat().st_size > 8 * 1024 * 1024
                        or not 0 < output.stat().st_size <= limits.max_output_bytes):
                    raise VideoAnalysisError("Analysis could not finish. Please try a shorter clip.")
                metadata = json.loads(result_file.read_text(encoding="utf-8"))
                return AnalysisResult(**metadata, annotated_video=output.read_bytes())
            finally:
                # Stop native work BEFORE removing the parent-owned directory,
                # including when Streamlit interrupts this script with a rerun.
                if worker is not None and worker.poll() is None:
                    worker.terminate()
                    try:
                        worker.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        worker.kill()
                        worker.wait(timeout=2)
    finally:
        slots.release()
