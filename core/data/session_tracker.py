"""Workout aggregates with explicit clocks and idempotent, opt-in export.

Inference threads only collect data; the authenticated UI persists snapshots.
"""

import csv
import io
import os
import threading
import time
from copy import deepcopy
from uuid import uuid4

from core.utils.config import DATASET_CSV_PATH

_EXPORT_LOCK = threading.Lock()
FEATURE_COLUMNS = [
    "rep_id", "workout_id", "participant_id", "exercise", "symmetry",
    "range_of_motion", "posture", "control", "rep_score", "rep_label",
    "label_source", "expert_label", "duration_secs", "moving_duration_secs", "travel_deg", "failed_gates",
]


class WorkoutSession:
    def __init__(self, media_clock: bool = False):
        self.workout_id = str(uuid4())
        self.media_clock = media_clock
        self._start_time = 0.0
        self._media_elapsed = 0.0
        self._stopped_elapsed: float | None = None
        self._started = False
        self._rep_log: list[dict] = []
        self._all_feature_rows: list[dict] = []
        self._exported: dict[str, set[str]] = {}
        self.total_reps = self.clean_reps = self.bad_reps = 0
        self.total_calories = 0.0
        self.session_id: int | None = None

    def start(self) -> None:
        if not self._started:
            self._start_time = time.monotonic()
            self._started = True

    def advance_media(self, elapsed: float) -> None:
        if self._stopped_elapsed is None:
            self._media_elapsed = max(self._media_elapsed, float(elapsed))

    @property
    def elapsed(self) -> float:
        if self._stopped_elapsed is not None:
            return self._stopped_elapsed
        if not self._started:
            return 0.0
        return self._media_elapsed if self.media_clock else time.monotonic() - self._start_time

    @property
    def finalized(self) -> bool:
        return self._stopped_elapsed is not None

    def stop(self) -> dict:
        if not self.finalized:
            self._stopped_elapsed = self.elapsed
        return self.summary()

    def record_rep(self, exercise_key: str, rep_score: float,
                   calories: float, is_clean: bool) -> None:
        if self.finalized:
            return
        self._rep_log.append({"time": self.elapsed, "exercise": exercise_key,
                              "score": rep_score, "is_clean": is_clean})
        self.total_reps += 1
        self.total_calories += calories
        self.clean_reps += int(is_clean)
        self.bad_reps += int(not is_clean)

    def add_feature_row(self, row: dict) -> None:
        if self.finalized:
            return
        feature = deepcopy(row)
        feature.setdefault("rep_id", str(uuid4()))
        feature["workout_id"] = self.workout_id
        feature.setdefault("label_source", "rule")
        self._all_feature_rows.append(feature)

    @property
    def feature_rows(self) -> list[dict]:
        return deepcopy(self._all_feature_rows)

    @property
    def reps_per_minute(self) -> float:
        return round(self.total_reps * 60 / self.elapsed, 1) if self.elapsed >= 0.6 else 0.0

    @property
    def avg_rep_score(self) -> float:
        return round(sum(r["score"] for r in self._rep_log) / len(self._rep_log), 1) \
            if self._rep_log else 0.0

    def summary(self) -> dict:
        return {
            "total_reps": self.total_reps, "clean_reps": self.clean_reps,
            "bad_reps": self.bad_reps, "calories": round(self.total_calories, 2),
            "duration_secs": round(self.elapsed, 3), "reps_per_min": self.reps_per_minute,
            "avg_rep_score": self.avg_rep_score,
            "exercises": sorted({r["exercise"] for r in self._rep_log}),
            "workout_id": self.workout_id,
        }

    def csv_bytes(self) -> bytes:
        text = io.StringIO(newline="")
        writer = csv.DictWriter(text, fieldnames=FEATURE_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(self._all_feature_rows)
        return text.getvalue().encode("utf-8")

    def export_csv(self, feature_rows: list | None = None, path: str | None = None) -> str:
        """Explicit local export; no server-wide CSV is written by web sessions."""
        destination = os.path.abspath(path or DATASET_CSV_PATH)
        rows = feature_rows if feature_rows is not None else self._all_feature_rows
        exported = self._exported.setdefault(destination, set())
        with _EXPORT_LOCK:
            pending = []
            for row in rows:
                row.setdefault("rep_id", str(uuid4()))
                if row["rep_id"] not in exported:
                    pending.append(row)
            if not pending:
                return destination
            exists = os.path.isfile(destination) and os.path.getsize(destination) > 0
            if exists:
                with open(destination, newline="", encoding="utf-8") as source:
                    if next(csv.reader(source), []) != FEATURE_COLUMNS:
                        raise ValueError("Export schema differs; choose a new output filename")
            with open(destination, "a", newline="", encoding="utf-8") as target:
                writer = csv.DictWriter(target, fieldnames=FEATURE_COLUMNS, extrasaction="ignore")
                if not exists:
                    writer.writeheader()
                writer.writerows(pending)
            exported.update(row["rep_id"] for row in pending)
        return destination
