"""Desktop trainer; local analysis needs no cloud authentication."""

import argparse
import logging
import math

import cv2

from core.tracking.frame_pipeline import FramePipeline
from core.utils.config import WINDOW_TITLE, FRAME_WIDTH, FRAME_HEIGHT, EXERCISE_CONFIG, MAX_CONSECUTIVE_FAILURES
from core.utils.logger_setup import setup_logger
from core.utils.utils import show_summary

logger = logging.getLogger(__name__)


def main():
    parser = argparse.ArgumentParser(description="AI Smart Fitness Trainer")
    parser.add_argument("--source", default="webcam", help="webcam or video file")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--export", default=None, help="Explicit local CSV destination (optional)")
    args = parser.parse_args()
    setup_logger(args.verbose)
    is_video = args.source != "webcam"
    cap = cv2.VideoCapture(args.source if is_video else 0)
    pipeline = None
    try:
        if not cap.isOpened():
            logger.error("Cannot open video source")
            return
        fps = float(cap.get(cv2.CAP_PROP_FPS)) if is_video else 30.0
        if not math.isfinite(fps) or fps <= 0 or fps > 240:
            raise ValueError("The video must have a valid source FPS in (0, 240]")
        if not is_video:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_WIDTH)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_HEIGHT)
        pipeline = FramePipeline(exercise_key="squats", in_setup=not is_video, video_mode=is_video)
        consecutive_failures = 0
        while True:
            success, img = cap.read()
            if not success:
                consecutive_failures += 1
                if is_video or consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    break
                continue
            consecutive_failures = 0
            cv2.imshow(WINDOW_TITLE, pipeline.process_frame(img, src_fps=fps))
            key = cv2.waitKey(1) & 0xFF
            for exercise_key, cfg in EXERCISE_CONFIG.items():
                if key == cfg["key"] and exercise_key != pipeline.current_key:
                    pipeline.set_exercise(exercise_key)
                    break
            if key == ord("a"):
                pipeline.toggle_auto_mode()
            if key == ord("d"):
                pipeline.show_debug = not pipeline.show_debug
            if key == ord("q"):
                break
        s = pipeline.finalize()
        export = getattr(args, "export", None)
        if isinstance(export, str) and export:
            pipeline.session.export_csv(path=export)
        show_summary(reps=s["total_reps"], clean_reps=s["clean_reps"], bad_reps=s["bad_reps"],
                     calories=s["calories"], elapsed_secs=s["duration_secs"],
                     exercise_name=", ".join(s.get("exercises", [])) or pipeline.current_key,
                     avg_symmetry=s["avg_symmetry"], avg_form=s["avg_form"],
                     avg_rep_score=s["avg_rep_score"], reps_per_min=s["reps_per_min"])
    finally:
        try:
            cap.release()
        finally:
            try:
                if pipeline is not None:
                    pipeline.close()
            finally:
                cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
