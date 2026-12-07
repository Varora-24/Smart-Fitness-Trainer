# ============================================================
#  setup_mode.py  –  Camera placement guide & auto-detect
# ============================================================
#  CameraSetup  : checks that all body parts are visible
#                 before allowing the workout to start.
# ============================================================

import time
import cv2
from collections import deque
from core.utils.config import (
    SETUP_LANDMARKS, SETUP_VISIBILITY_THRESHOLD,
    SETUP_HOLD_SECONDS,
    FRAME_WIDTH, FRAME_HEIGHT,
    COLOR_GREEN, COLOR_RED, COLOR_WHITE,
    COLOR_CYAN, COLOR_ORANGE,
)


# ── Helper ────────────────────────────────────────────────────
def draw_rect_alpha(img, pt1, pt2, color, alpha=0.5):
    overlay = img.copy()
    cv2.rectangle(overlay, pt1, pt2, color, cv2.FILLED)
    cv2.addWeighted(overlay, alpha, img, 1 - alpha, 0, img)


# ═══════════════════════════════════════════════════════════════
class CameraSetup:
    """
    Runs a setup phase that checks full-body visibility.

    Call check(results) once per frame; it returns True once the
    user has been fully visible for SETUP_HOLD_SECONDS seconds.
    """

    def __init__(self):
        self._hold_start : float | None = None   # when continuous visibility began
        self._history: deque[bool] = deque(maxlen=5)

    # ── Main check ──────────────────────────────────────────
    def check(self, results) -> bool:
        """
        Parameters
        ----------
        results : mediapipe pose results object

        Returns
        -------
        True  -> full body visible long enough; exit setup mode
        False -> still waiting
        """
        visibility = self._check_landmarks(results)
        all_ok     = all(visibility.values())
        self._history.append(all_ok)

        ok_count = sum(self._history)
        total_count = len(self._history)

        # Allow up to 1 bad frame in a rolling window of 5 frames
        if total_count >= 5:
            sufficient = (ok_count >= 4)
        else:
            sufficient = (ok_count == total_count)

        if sufficient:
            if self._hold_start is None:
                self._hold_start = time.monotonic()
            elapsed = time.monotonic() - self._hold_start
            if elapsed >= SETUP_HOLD_SECONDS:
                return True          # ready to start!
        else:
            self._hold_start = None  # reset timer if too many bad frames

        return False

    def draw_overlay(self, img, results):
        """Render the setup checklist and guidance text."""
        visibility = self._check_landmarks(results)

        # Dark background panel
        draw_rect_alpha(img, (0, 0), (FRAME_WIDTH, FRAME_HEIGHT),
                        (10, 10, 30), alpha=0.55)

        # Title
        title = "CAMERA SETUP MODE"
        tw = cv2.getTextSize(title, cv2.FONT_HERSHEY_PLAIN, 3, 3)[0][0]
        cv2.putText(img, title, (FRAME_WIDTH // 2 - tw // 2, 70),
                    cv2.FONT_HERSHEY_PLAIN, 3, COLOR_CYAN, 3)
        cv2.line(img, (100, 90), (FRAME_WIDTH - 100, 90), COLOR_CYAN, 2)

        # Checklist
        y = 140
        for part, ok in visibility.items():
            mark  = "OK" if ok else "X"
            color = COLOR_GREEN if ok else COLOR_RED
            cv2.putText(img, f"{part:<12}: {mark}",
                        (FRAME_WIDTH // 2 - 120, y),
                        cv2.FONT_HERSHEY_PLAIN, 2.0, color, 2)
            y += 50

        # Guidance hint (passes results for position-based advice)
        hint = self._guidance_hint(visibility, results)
        if hint:
            hw = cv2.getTextSize(hint, cv2.FONT_HERSHEY_PLAIN, 1.8, 2)[0][0]
            cv2.putText(img, hint,
                        (FRAME_WIDTH // 2 - hw // 2, y + 30),
                        cv2.FONT_HERSHEY_PLAIN, 1.8, COLOR_ORANGE, 2)

        # Progress bar (time held)
        if self._hold_start is not None:
            elapsed = time.monotonic() - self._hold_start
            pct     = min(elapsed / SETUP_HOLD_SECONDS, 1.0)
            bar_w   = 400
            bx      = FRAME_WIDTH // 2 - bar_w // 2
            by      = FRAME_HEIGHT - 80
            cv2.rectangle(img, (bx, by), (bx + bar_w, by + 30), (80, 80, 80), cv2.FILLED)
            cv2.rectangle(img, (bx, by),
                          (bx + int(bar_w * pct), by + 30), COLOR_GREEN, cv2.FILLED)
            cv2.rectangle(img, (bx, by), (bx + bar_w, by + 30), COLOR_WHITE, 2)
            cv2.putText(img, "Hold still…",
                        (bx, by - 10),
                        cv2.FONT_HERSHEY_PLAIN, 1.5, COLOR_WHITE, 2)

    # ── Private helpers ─────────────────────────────────────
    def _check_landmarks(self, results) -> dict:
        """Return {part_name: bool} for each group in SETUP_LANDMARKS."""
        status = {}
        for part, ids in SETUP_LANDMARKS.items():
            if results is None or not results.pose_landmarks:
                status[part] = False
                continue
            lms = results.pose_landmarks.landmark
            status[part] = all(
                i < len(lms) and lms[i].visibility >= SETUP_VISIBILITY_THRESHOLD
                for i in ids
            )
        return status

    def _guidance_hint(self, visibility: dict, results=None) -> str:
        """
        ISSUE 7: Produce specific placement guidance based on which
        landmarks are missing and, when possible, their estimated
        positions relative to the frame.
        """
        has_upper = visibility.get("Head") and visibility.get("Shoulders")
        has_lower = visibility.get("Knees") and visibility.get("Ankles")
        has_mid   = visibility.get("Hips")

        # Both upper and lower missing → probably too close
        if not has_upper and not has_lower:
            return "Step back – move 1-2 meters from camera"

        # Lower body missing → camera too high or user too close
        if not has_lower:
            if has_upper and has_mid:
                return "Step back or lower the camera slightly"
            return "Lower body not visible – move back 1-2 meters"

        # Upper body missing → camera too low or user too far
        if not has_upper:
            return "Upper body missing – raise the camera"

        # Hips missing but legs/head visible → user not centred
        if not has_mid:
            return "Center yourself in frame"

        if all(visibility.values()):
            return "Great! Hold still to start…"

        return "Adjust your position so your full body is visible"
