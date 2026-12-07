"""WebRTC processors with bounded resources and explicit, synchronized lifecycle.

streamlit-webrtc owns the processing thread. No additional polling worker and
no Streamlit state or database client are accessed here.
"""

import logging
import os
import threading
import time
from copy import deepcopy
from uuid import uuid4

import av

from core.tracking.frame_pipeline import FramePipeline
from core.tracking.pose_module import PoseDetector
from core.tracking.yoga_tracker import YogaPoseTracker
from core.tracking.surya_namaskar_tracker import SuryaNamaskarTracker
from core.utils.voice_coach import VoiceCoach
from core.utils.config import TRACKING_GAP_SECONDS
from core.tracking.surya_namaskar_tracker import SURYA_NAMASKAR_STEPS

logger = logging.getLogger(__name__)
_STREAM_SLOTS = threading.BoundedSemaphore(max(1, int(os.getenv("SMARTTRAINER_MAX_LIVE_STREAMS", "2"))))


class LiveVideoProcessor:
    def __init__(self, exercise_key="squats", owner_id="", pipeline_factory=FramePipeline):
        if not _STREAM_SLOTS.acquire(blocking=False):
            raise RuntimeError("Live trainer is busy. Please retry when another camera stops.")
        self._lock = threading.RLock()
        self.owner_id = owner_id
        self.ended = False
        self.error = ""
        self._summary = None
        self._frame_count = 0
        self._last_frame_at = None
        try:
            self.pipeline = pipeline_factory(exercise_key=exercise_key, in_setup=False)
            self.pipeline.is_browser = True
        except Exception:
            _STREAM_SLOTS.release()
            raise

    def configure(self, exercise_key, auto_mode=False, show_debug=False):
        with self._lock:
            if not self.ended:
                if not auto_mode and exercise_key != self.pipeline.current_key:
                    self.pipeline.set_exercise(exercise_key)
                self.pipeline.auto_mode = auto_mode
                self.pipeline.show_debug = show_debug

    def recv(self, frame):
        with self._lock:
            if self.ended:
                return frame
            try:
                now = time.monotonic()
                img = frame.to_ndarray(format="bgr24")
                img = self.pipeline.process_frame(img, current_time=now)
                self._frame_count += 1
                self._last_frame_at = now
                return av.VideoFrame.from_ndarray(img, format="bgr24")
            except Exception:
                logger.exception("Live inference stopped")
                self.error = "Tracking stopped because a frame could not be processed. Restart the camera."
                self.on_ended()
                return frame

    async def recv_queued(self, frames):
        # Drop stale queued frames; never build a second worker/queue.
        return [self.recv(frames[-1])] if frames else []

    def on_ended(self):
        with self._lock:
            if self.ended:
                return
            self.ended = True
            try:
                self._summary = self.pipeline.finalize()
            except Exception:
                logger.exception("Could not finalize live workout")
                self.error = "Workout finalization failed. Download the available measurements."
            finally:
                try:
                    self.pipeline.close()
                except Exception:
                    logger.exception("Could not close live pose detector")
                finally:
                    _STREAM_SLOTS.release()

    def snapshot(self):
        with self._lock:
            summary = deepcopy(self._summary or self.pipeline.get_summary())
            rows = deepcopy(self.pipeline.session.feature_rows)
            return {
                "owner_id": self.owner_id,
                "summary": summary, "feature_rows": rows,
                "workout_id": self.pipeline.session.workout_id,
                "exercise": summary.get("exercises", [self.pipeline.current_key]),
                "ended": self.ended, "error": self.error,
                "frame_count": self._frame_count,
                "seconds_since_frame": time.monotonic() - self._last_frame_at
                    if self._last_frame_at is not None else None,
            }

    def csv_bytes(self):
        with self._lock:
            return self.pipeline.session.csv_bytes()


class YogaVideoProcessor:
    def __init__(self, pose_key="mountain_pose", mode="single_pose", owner_id="",
                 detector_factory=PoseDetector):
        if not _STREAM_SLOTS.acquire(blocking=False):
            raise RuntimeError("Live trainer is busy. Please retry when another camera stops.")
        self._lock = threading.RLock()
        self.owner_id = owner_id
        self.mode = mode
        self.pose_key = pose_key
        self.ended = False
        self.error = ""
        self.workout_id = str(uuid4())
        self._start = None
        self._elapsed = 0.0
        self._valid_seconds = 0.0
        self._last_at = None
        self._last_valid = False
        self._score_sum = 0.0
        self._frames = 0
        self._longest = 0.0
        self._completed = False
        self.detector = None
        try:
            self.voice = VoiceCoach()
            self.detector = detector_factory()
            self.tracker = SuryaNamaskarTracker() if mode == "surya_namaskar" else YogaPoseTracker(pose_key)
        except Exception:
            try:
                if self.detector is not None:
                    self.detector.close()
            finally:
                _STREAM_SLOTS.release()
            raise

    def recv(self, frame):
        with self._lock:
            if self.ended:
                return frame
            try:
                now = time.monotonic()
                if self._start is None:
                    self._start = now
                img = FramePipeline._letterbox(frame.to_ndarray(format="bgr24"))
                self.detector.find_pose(img, draw=True)
                lms = self.detector.find_position(img, draw=False)
                self.tracker.update(self.detector, img, lms, draw=True, current_time=now)
                self._elapsed = now - self._start
                guided = (self.mode == "surya_namaskar" and
                          SURYA_NAMASKAR_STEPS[self.tracker.step_idx]["mode"] == "fallback")
                valid = self.tracker.is_holding_correctly and not guided
                if (self._last_at is not None and self._last_valid and valid
                        and 0 < now - self._last_at <= TRACKING_GAP_SECONDS):
                    self._valid_seconds += now - self._last_at
                self._last_valid = valid
                self._last_at = now
                self._frames += 1
                self._score_sum += self.tracker.alignment_score
                self._longest = max(self._longest, self.tracker.hold_duration_secs)
                completed = getattr(self.tracker, "sequence_completed", False) \
                    or getattr(self.tracker, "pose_completed", False)
                self._completed = self._completed or completed
                if self.tracker.active_feedback:
                    self.voice.say(self.tracker.active_feedback, is_browser=True)
                return av.VideoFrame.from_ndarray(img, format="bgr24")
            except Exception:
                logger.exception("Yoga inference stopped")
                self.error = "Yoga tracking stopped because a frame could not be processed. Restart the camera."
                self.on_ended()
                return frame

    async def recv_queued(self, frames):
        return [self.recv(frames[-1])] if frames else []

    def on_ended(self):
        with self._lock:
            if not self.ended:
                self.ended = True
                try:
                    self.detector.close()
                except Exception:
                    logger.exception("Could not close yoga pose detector")
                finally:
                    _STREAM_SLOTS.release()

    def snapshot(self):
        with self._lock:
            score = self._score_sum / self._frames if self._frames else 0.0
            key = "surya_namaskar" if self.mode == "surya_namaskar" else self.pose_key
            return {
                "owner_id": self.owner_id,
                "summary": {"total_reps": 0, "clean_reps": 0, "bad_reps": 0,
                            "workout_type": "surya_namaskar" if self.mode == "surya_namaskar" else "yoga",
                            "calories": 0.0, "duration_secs": round(self._elapsed, 3),
                            "avg_rep_score": round(score, 1), "avg_form": round(score, 1),
                            "valid_hold_secs": round(self._valid_seconds, 3),
                            "longest_hold_secs": round(self._longest, 3),
                            "pose_completed": self._completed, "exercises": [key]},
                "feature_rows": [], "workout_id": self.workout_id, "exercise": [key],
                "ended": self.ended, "error": self.error, "frame_count": self._frames,
                "alignment_score": self.tracker.alignment_score,
                "hold_duration_secs": self.tracker.hold_duration_secs,
                "is_holding": self.tracker.is_holding_correctly,
                "active_feedback": self.tracker.active_feedback,
                "pose_completed": self._completed,
                "step_idx": getattr(self.tracker, "step_idx", 0),
            }
