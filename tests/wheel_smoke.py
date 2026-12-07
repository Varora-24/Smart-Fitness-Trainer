"""Verify an installed wheel's resources and native inference outside the checkout.

Usage: python tests/wheel_smoke.py <pip --target installation directory>
The dependency environment must already contain requirements.txt.
"""

import os
from pathlib import Path
import sys
import tempfile


def main():
    installed = Path(sys.argv[1]).resolve(strict=True)
    checkout = Path(__file__).resolve().parents[1]
    # A checkout on sys.path must not hide missing files in the installed wheel.
    sys.path[:] = [entry for entry in sys.path if entry and Path(entry).resolve() != checkout]
    sys.path.insert(0, str(installed))
    os.chdir(tempfile.gettempdir())

    import app
    import core
    import numpy as np
    from core.tracking.pose_module import PoseDetector
    from core.utils.config import EXERCISE_CONFIG, YOGA_POSE_CONFIG

    core_path = Path(core.__file__).resolve().parent
    app_path = Path(app.__file__).resolve().parent
    assert core_path == installed / "core", core_path
    assert app_path == installed / "app", app_path
    assert (core_path / "resources/pose_landmarker_lite.task").is_file()
    assert "Apache 2.0" in (core_path / "resources/README.md").read_text(encoding="utf-8")
    assert (app_path / "Home.py").is_file()
    assert (app_path / "pages/1_Live_Trainer.py").is_file()
    assert (app_path / "assets/icons/logo_arogya.png").is_file()
    assert (app_path / "static/css/tailwind.css").is_file()
    for config in [*EXERCISE_CONFIG.values(), *YOGA_POSE_CONFIG.values()]:
        image = config.get("image_url")
        if image and not image.startswith(("http://", "https://")):
            assert (installed / image).is_file(), image
    assert not (installed / ".env").exists()
    assert not (installed / ".streamlit/secrets.toml").exists()

    detector = PoseDetector()
    try:
        image = np.zeros((64, 64, 3), dtype=np.uint8)
        result = detector.find_pose(image, draw=False)
        assert result.shape == image.shape
        assert detector.find_position(result, draw=False) == []
    finally:
        detector.close()
        detector.close()
    print("Installed wheel: packaged model, license, pages, UI assets and native inference passed.")


if __name__ == "__main__":
    main()
