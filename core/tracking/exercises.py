"""Observable movement cycles, timestamp-based velocity, mandatory quality gates."""
import math
import time
from collections import deque
from typing import Any

import numpy as np

from core.utils.config import (
    EXERCISE_CONFIG, LANDMARK_VISIBILITY_THRESHOLD, LANDMARK_NAMES,
    FEEDBACK_DEPTH_THRESHOLD, SYMMETRY_WARN_TEXT, VISIBILITY_WARN_TEXT,
    FORM_WEIGHT_SYMMETRY, FORM_WEIGHT_ROM, FORM_WEIGHT_POSTURE,
    FORM_WEIGHT_CONTROL, CLEAN_REP_SCORE_THRESHOLD,
    MAX_ANGULAR_VELOCITY_DEG_PER_SECOND, TRACKING_GAP_SECONDS,
    ANGLE_SMOOTH_TIME_SECONDS, MIN_ANGULAR_MOTION_DEG_PER_SECOND,
)


class ExerciseTracker:
    """Explicit timestamps use media seconds; live tracking uses a monotonic clock."""

    def __init__(self, exercise_key: str):
        if exercise_key not in EXERCISE_CONFIG:
            raise ValueError(f"Unknown exercise '{exercise_key}'. Valid: {list(EXERCISE_CONFIG)}")
        self.key, self.cfg = exercise_key, EXERCISE_CONFIG[exercise_key]
        self.total_reps = self.clean_reps = self.bad_reps = 0
        self.calories = 0.0
        self.stage = "up"
        self.percentage = self.left_angle = self.right_angle = self.avg_angle = 0.0
        self.posture_angle = self.form_score = self.rep_score = self.velocity = 0.0
        self.symmetry_score = 0.0
        self.symmetry_available = False
        self.feedback = ""
        self.is_asymmetric = self.bad_posture = self.low_visibility = False
        self.missing_landmarks: list[str] = []
        self.rep_just_finished = False
        self.last_rep_min_angle, self.last_rep_max_angle = 360.0, 0.0
        self.last_rep_velocity_samples: list[float] = []
        self.last_rep_rom_score = self.last_rep_control_score = 0.0
        self.last_rep_was_clean = False
        self.last_rep_duration = self.last_rep_travel_deg = self.last_rep_posture_delta = 0.0
        self.last_rep_moving_duration = 0.0
        self.last_rep_gates_passed = True
        self.last_rep_failed_gates: list[str] = []
        self.last_rep_time = float("-inf")
        self._all_rep_scores: list[float] = []
        self._all_sym_scores: list[float] = []
        self._all_form_scores: list[float] = []
        self._feature_rows: list[dict[str, Any]] = []
        self._clock_mode = self._last_frame_time = self._prev_avg_angle = None
        self._filtered: dict[str, float] = {}
        self._visible_sides = (False, False)
        self._tracked_sides = None
        self._armed, self._rest_angle, self._active_side = False, None, None
        self._reset_rep()

    @property
    def reps(self):
        return self.total_reps

    @property
    def avg_symmetry(self):
        return round(float(np.mean(self._all_sym_scores)), 1) if self._all_sym_scores else 0.0

    @property
    def avg_form(self):
        return round(float(np.mean(self._all_form_scores)), 1) if self._all_form_scores else 0.0

    @property
    def avg_rep_score(self):
        return round(float(np.mean(self._all_rep_scores)), 1) if self._all_rep_scores else 0.0

    def _reset_rep(self):
        self._rep_start_time = None
        self._rep_min_angle, self._rep_max_angle = 360.0, 0.0
        self._sym_samples, self._posture_samples, self._velocity_samples = (
            deque(maxlen=300), deque(maxlen=300), deque(maxlen=300))
        self._posture_baseline = None
        self._posture_baselines = {}
        self._max_posture_delta = self._peak_velocity = 0.0
        self._moving_duration = 0.0
        self._bad_posture_seen = False

    def mark_missing(self, current_time=None):
        """Discard incomplete motion; an unobserved transition cannot count a rep."""
        self._reset_rep()
        self._armed, self._rest_angle, self._active_side = False, None, None
        self._filtered.clear()
        self._last_frame_time = self._prev_avg_angle = None
        self._tracked_sides = None
        self.stage = "up"
        self.rep_just_finished = False
        self.low_visibility = True
        self.symmetry_available = self.is_asymmetric = False
        self.feedback = VISIBILITY_WARN_TEXT

    def _check_visibility(self, detector):
        self.missing_landmarks = []
        results = getattr(detector, "results", None)
        pose = getattr(results, "pose_landmarks", None)
        landmarks = getattr(pose, "landmark", []) if pose else []
        missing, visible = [], []
        for side in ("left", "right"):
            required = set(self.cfg[f"landmarks_{side}"]) | set(self.cfg[f"posture_chain_{side}"])
            absent = [i for i in required if i >= len(landmarks)
                      or not math.isfinite(float(landmarks[i].visibility))
                      or landmarks[i].visibility < LANDMARK_VISIBILITY_THRESHOLD]
            missing.append(absent)
            visible.append(not absent)
        self._visible_sides = tuple(visible)
        if any(visible):
            return True
        self.missing_landmarks = [LANDMARK_NAMES.get(i, str(i)) for i in min(missing, key=len)]
        return False

    def _smooth(self, key, value, dt):
        alpha = 1 - math.exp(-dt / ANGLE_SMOOTH_TIME_SECONDS) if dt > 0 else 1.0
        result = self._filtered.get(key, value) + alpha * (value - self._filtered.get(key, value))
        self._filtered[key] = result
        return result

    def update(self, detector, img, lm_list, draw=True, current_time=None):
        mode = "video" if current_time is not None else "live"
        now = float(current_time) if current_time is not None else time.monotonic()
        if not math.isfinite(now):
            raise ValueError("Frame timestamp must be finite")
        if self._clock_mode not in (None, mode):
            self.mark_missing(now)
        self._clock_mode = mode
        previous_time = self._last_frame_time
        dt = now - previous_time if previous_time is not None else 0.0
        if previous_time is not None and dt <= 0:
            return
        if previous_time is not None and dt > TRACKING_GAP_SECONDS:
            self.mark_missing(now)
            previous_time, dt = None, 0.0
        self.rep_just_finished = self.bad_posture = False
        if not lm_list or not self._check_visibility(detector):
            missing = self.missing_landmarks.copy()
            self.mark_missing(now)
            self.missing_landmarks = missing
            if missing:
                self.feedback = f"{' & '.join(missing[:2])} not clearly visible"
            return
        self.low_visibility = False
        if self._tracked_sides not in (None, self._visible_sides):
            # Different limbs/averages are not interchangeable evidence of one
            # continuous rep. Reacquire a start pose after visibility changes.
            self.mark_missing(now)
            previous_time, dt = None, 0.0
            self.low_visibility = False
        self._tracked_sides = self._visible_sides
        self._last_frame_time = now
        left_ok, right_ok = self._visible_sides
        angles, postures = {}, {}
        for side, visible in (("left", left_ok), ("right", right_ok)):
            if not visible:
                continue
            chain, posture_chain = self.cfg[f"landmarks_{side}"], self.cfg[f"posture_chain_{side}"]
            if max(*chain, *posture_chain) >= len(lm_list):
                self.mark_missing(now)
                return
            raw = float(detector.find_angle(img, *chain, draw=draw))
            posture = float(detector.find_angle(img, *posture_chain, draw=False))
            if not all(math.isfinite(v) and 0 <= v <= 180 for v in (raw, posture)):
                self.mark_missing(now)
                return
            angles[side], postures[side] = self._smooth(side, raw, dt), posture
        self.left_angle = angles.get("left", angles.get("right", 0.0))
        self.right_angle = angles.get("right", angles.get("left", 0.0))
        if self.key == "lunges":
            side = self._active_side if self._active_side in angles else min(angles, key=angles.get)
            self.avg_angle = angles[side]
        else:
            self.avg_angle = float(np.mean(list(angles.values())))
        previous_angle = self._prev_avg_angle
        self.velocity = abs(self.avg_angle - previous_angle) / dt if previous_angle is not None and dt > 0 else 0.0
        self._prev_avg_angle = self.avg_angle
        self.posture_angle = float(np.mean(list(postures.values())))
        for side, value in postures.items():
            self._posture_baselines.setdefault(side, value)
        p_delta = max(abs(value - self._posture_baselines[side]) for side, value in postures.items())
        self._posture_baseline = float(np.mean(list(self._posture_baselines.values())))
        post_ok = (p_delta <= self.cfg.get("posture_delta_threshold", 20.0) if self.key == "curls"
                   else all(self.cfg["posture_min_angle"] <= value <= self.cfg["posture_max_angle"] for value in postures.values()))
        self.bad_posture = not post_ok
        self.symmetry_available = left_ok and right_ok and self.key != "lunges"
        diff = abs(self.left_angle - self.right_angle)
        self.symmetry_score = float(np.clip(100 - 2 * diff, 0, 100)) if self.symmetry_available else 0.0
        self.is_asymmetric = self.symmetry_available and diff > self.cfg["symmetry_threshold"]
        direction_up = self.cfg.get("depth_direction") == "up"
        self.percentage = float(np.clip(np.interp(self.avg_angle, self.cfg["angle_range"],
                                                  (0, 100) if direction_up else (100, 0)), 0, 100))
        control = float(np.clip(100 - max(0, self.velocity - MAX_ANGULAR_VELOCITY_DEG_PER_SECOND) / 15, 20, 100))
        sw = FORM_WEIGHT_SYMMETRY if self.symmetry_available else 0.0
        self.form_score = (sw * self.symmetry_score + FORM_WEIGHT_ROM * self.percentage
                           + FORM_WEIGHT_POSTURE * (100 if post_ok else 0)
                           + FORM_WEIGHT_CONTROL * control) / (1 - FORM_WEIGHT_SYMMETRY + sw)
        if self.bad_posture:
            self.feedback = self.cfg["feedback_posture"]
        elif self.is_asymmetric:
            self.feedback = SYMMETRY_WARN_TEXT
        else:
            self.feedback = self.cfg["feedback_low"] if self.percentage < FEEDBACK_DEPTH_THRESHOLD else self.cfg["feedback_good"]
        start_boundary = (self.avg_angle <= self.cfg["stage_down_threshold"] if direction_up
                          else self.avg_angle >= self.cfg["stage_up_threshold"])
        if self._rep_start_time is None:
            if not self._armed:
                if start_boundary:
                    self._armed, self._rest_angle = True, self.avg_angle
                return
            travel = self.avg_angle - self._rest_angle if direction_up else self._rest_angle - self.avg_angle
            if travel < 5:
                self._rest_angle = min(self._rest_angle, self.avg_angle) if direction_up else max(self._rest_angle, self.avg_angle)
                return
            self._rep_start_time = previous_time if previous_time is not None else now
            self._rep_min_angle = min(previous_angle if previous_angle is not None else self.avg_angle, self.avg_angle)
            self._rep_max_angle = max(previous_angle if previous_angle is not None else self.avg_angle, self.avg_angle)
            if self.key == "lunges":
                self._active_side = min(angles, key=angles.get)
        self._rep_min_angle = min(self._rep_min_angle, self.avg_angle)
        self._rep_max_angle = max(self._rep_max_angle, self.avg_angle)
        if self.symmetry_available:
            self._sym_samples.append(self.symmetry_score)
        self._posture_samples.append(100.0 if post_ok else 0.0)
        self._velocity_samples.append(control)
        self._bad_posture_seen |= not post_ok
        self._max_posture_delta = max(self._max_posture_delta, p_delta)
        self._peak_velocity = max(self._peak_velocity, self.velocity)
        if self.velocity >= MIN_ANGULAR_MOTION_DEG_PER_SECOND:
            self._moving_duration += dt
        if self.avg_angle < self.cfg["stage_down_threshold"]:
            self.stage = "down"
        if self.avg_angle > self.cfg["stage_up_threshold"] and (direction_up or self.stage == "down"):
            self.stage, self.last_rep_time = "up", now
            self._finish_rep(now)
            self._armed = not direction_up
            self._rest_angle = self.avg_angle if self._armed else None
            self._active_side = None

    def _compute_rom_score(self):
        target = self.cfg.get("rom_min_angle", 90.0)
        gap = target - self._rep_max_angle if self.cfg.get("depth_direction") == "up" else self._rep_min_angle - target
        return float(np.clip(100 - max(0, gap) * 2, 0, 100))

    def _finish_rep(self, current_time=None):
        now = time.monotonic() if current_time is None else current_time
        duration = max(0, now - self._rep_start_time) if self._rep_start_time is not None else 0.0
        travel = abs(self._rep_max_angle - self._rep_min_angle)
        rep_sym = float(np.mean(self._sym_samples)) if self._sym_samples else 0.0
        rep_posture = float(np.mean(self._posture_samples)) if self._posture_samples else 0.0
        rep_control = float(np.mean(self._velocity_samples)) if self._velocity_samples else 0.0
        rep_rom = self._compute_rom_score()
        sw = FORM_WEIGHT_SYMMETRY if self._sym_samples else 0.0
        base = (sw * rep_sym + FORM_WEIGHT_ROM * rep_rom + FORM_WEIGHT_POSTURE * rep_posture
                + FORM_WEIGHT_CONTROL * rep_control) / (1 - FORM_WEIGHT_SYMMETRY + sw)
        failed = []
        if self._moving_duration < self.cfg.get("min_duration_secs", 0) or self._peak_velocity > MAX_ANGULAR_VELOCITY_DEG_PER_SECOND:
            failed.append("tempo")
        if rep_rom < 100 or travel < self.cfg.get("min_rom_travel_deg", 0):
            failed.append("rom_completion")
        if self._max_posture_delta > self.cfg.get("max_posture_deviation_deg", 360):
            failed.append("stability")
        if self._bad_posture_seen or rep_posture < 100:
            failed.append("posture")
        score = float(base) if not failed else float(min(45, base * 0.5))
        self.rep_score = score
        self.total_reps += 1
        self.calories += self.cfg["kcal_per_rep"]
        self.last_rep_was_clean = not failed and score >= CLEAN_REP_SCORE_THRESHOLD
        self.clean_reps += int(self.last_rep_was_clean)
        self.bad_reps += int(not self.last_rep_was_clean)
        self.last_rep_min_angle, self.last_rep_max_angle = self._rep_min_angle, self._rep_max_angle
        self.last_rep_velocity_samples = list(self._velocity_samples)
        self.last_rep_rom_score, self.last_rep_control_score = rep_rom, rep_control
        self.last_rep_duration, self.last_rep_travel_deg = duration, travel
        self.last_rep_moving_duration = self._moving_duration
        self.last_rep_posture_delta = self._max_posture_delta
        self.last_rep_failed_gates, self.last_rep_gates_passed = failed, not failed
        self._all_rep_scores.append(score)
        if self._sym_samples:
            self._all_sym_scores.append(rep_sym)
        self._all_form_scores.append(score)
        self._feature_rows.append({"exercise": self.key,
                                   "symmetry": round(rep_sym, 2) if self._sym_samples else None,
                                   "range_of_motion": round(rep_rom, 2), "posture": round(rep_posture, 2),
                                   "control": round(rep_control, 2), "rep_score": round(score, 2),
                                   "rep_label": "good_rep" if self.last_rep_was_clean else "bad_rep",
                                   "duration_secs": round(duration, 4),
                                   "moving_duration_secs": round(self._moving_duration, 4),
                                   "travel_deg": round(travel, 2),
                                   "failed_gates": failed.copy()})
        self.rep_just_finished = True
        self._reset_rep()

    def apply_final_score(self, score):
        """Keep final score, counts and exported label in agreement after ML blending."""
        if not self._feature_rows:
            return float(np.clip(score, 0, 100))
        score = float(np.clip(score, 0, 100))
        if not self.last_rep_gates_passed:
            score = min(45.0, score)
        clean = self.last_rep_gates_passed and score >= CLEAN_REP_SCORE_THRESHOLD
        self.clean_reps += int(clean) - int(self.last_rep_was_clean)
        self.bad_reps += int(not clean) - int(not self.last_rep_was_clean)
        self.last_rep_was_clean, self.rep_score = clean, score
        self._all_rep_scores[-1] = self._all_form_scores[-1] = score
        self._feature_rows[-1].update(rep_score=round(score, 2), rep_label="good_rep" if clean else "bad_rep")
        return score

    def get_feature_rows(self):
        from copy import deepcopy
        return deepcopy(self._feature_rows)

    def reset(self):
        self.__init__(self.key)
