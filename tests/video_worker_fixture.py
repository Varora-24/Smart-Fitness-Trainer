"""Subprocess fixtures for worker lifecycle tests, with no native dependencies."""
import json
from pathlib import Path
import sys
import time


def main(mode, job_path):
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    directory = Path(job["directory"])
    if mode == "success":
        (directory / "output.mp4").write_bytes(b"worker-encoded-output")
        (directory / "result.json").write_text(json.dumps({
            "exercise": job["exercise"], "is_yoga": job["is_yoga"],
            "summary": {"duration_secs": 1}, "feature_rows": [], "yoga_scores": [],
            "frame_count": 30, "source_fps": 30, "processing_seconds": 0.1,
        }), encoding="utf-8")
    elif mode == "block":
        (directory / "decoder-open.tmp").write_bytes(b"temporary-native-state")
        progress = directory / "progress.tmp"
        progress.write_text(json.dumps({"fraction": 0.0, "count": -1}), encoding="utf-8")
        progress.replace(directory / "progress.json")
        while True:
            time.sleep(60)
    else:
        raise ValueError("Unknown fixture mode")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
