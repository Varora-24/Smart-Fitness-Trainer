"""Standalone video-worker entry point; never executes a Streamlit page."""

from dataclasses import fields
import json
import logging
from pathlib import Path
import sys

from core.video_analysis import AnalysisResult, VideoAnalysisError, VideoLimits, analyze_video


def main(job_path: str) -> None:
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    directory = Path(job["directory"])
    limits = VideoLimits(**job["limits"])

    def report(fraction, count):
        temporary = directory / "progress.tmp"
        temporary.write_text(json.dumps({"fraction": fraction, "count": count}), encoding="utf-8")
        temporary.replace(directory / "progress.json")

    try:
        source = Path(job["input_path"])
        if not 0 < source.stat().st_size <= limits.max_bytes:
            raise VideoAnalysisError("Upload a nonempty video no larger than 100 MB.")
        result = analyze_video(
            source.read_bytes(), job["exercise"], is_yoga=job["is_yoga"],
            limits=limits, progress=report, work_directory=directory,
        )
        (directory / "output.mp4").write_bytes(result.annotated_video)
        payload = {item.name: getattr(result, item.name)
                   for item in fields(AnalysisResult) if item.name != "annotated_video"}
        (directory / "result.json").write_text(json.dumps(payload, allow_nan=False), encoding="utf-8")
    except Exception as exc:
        logging.exception("Isolated video analysis failed")
        message = str(exc) if isinstance(exc, VideoAnalysisError) else "Analysis failed. Try another clip."
        (directory / "error.json").write_text(json.dumps({"error": message[:1000]}), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1])
