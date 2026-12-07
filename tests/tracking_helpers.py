"""Deterministic geometry adapters; trackers receive real source timestamps."""
from types import SimpleNamespace

from core.utils.config import EXERCISE_CONFIG


class Detector:
    def __init__(self, exercise="squats", posture=170.0):
        self.cfg = EXERCISE_CONFIG[exercise]
        self.left = self.right = 170.0
        self.posture_left = self.posture_right = posture
        self.results = SimpleNamespace(pose_landmarks=SimpleNamespace(
            landmark=[SimpleNamespace(visibility=1.0) for _ in range(33)]))

    def find_angle(self, image, p1, p2, p3, draw=False):
        chain = (p1, p2, p3)
        if chain == self.cfg["landmarks_left"]:
            return self.left
        if chain == self.cfg["landmarks_right"]:
            return self.right
        if chain == self.cfg["posture_chain_left"]:
            return self.posture_left
        return self.posture_right


LANDMARKS = [[index, 100, 100] for index in range(33)]


def sample(tracker, detector, now, left, right=None):
    detector.left, detector.right = left, left if right is None else right
    tracker.update(detector, None, LANDMARKS, draw=False, current_time=now)


def cycle(tracker, detector, fps=30, duration=3.0, start=170, target=75, offset=0.0,
          right_fixed=None):
    """An observed idle second, descent/extension, short dwell and return."""
    for index in range(round((duration + 1) * fps) + 1):
        now = index / fps
        phase = (now - 1) / duration
        if phase < 0:
            angle = start
        elif phase <= 0.45:
            angle = start + (target - start) * phase / 0.45
        elif phase <= 0.55:
            angle = target
        else:
            angle = target + (start - target) * (phase - 0.55) / 0.45
        sample(tracker, detector, offset + now, angle, right_fixed)
