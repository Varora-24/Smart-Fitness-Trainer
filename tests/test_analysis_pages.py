"""Streamlit regressions for retained results, account isolation and save feedback."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

import core.data.db as db
import core.utils.auth as auth
import core.utils.icons as icons
from core.video_analysis import AnalysisResult

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def authenticated_page(monkeypatch):
    monkeypatch.setattr(auth, "require_login", lambda: None)
    monkeypatch.setattr(icons, "get_icon_html", lambda *args, **kwargs: "")
    alerts = []
    monkeypatch.setattr(icons, "ui_alert", lambda message, **kwargs: alerts.append(message))
    return alerts


def video_page(owner="user-a"):
    result = AnalysisResult(
        exercise="mountain_pose", is_yoga=True,
        summary={"duration_secs": 10, "detected_secs": 10, "hold_secs": 0,
                 "longest_hold_secs": 0, "avg_alignment": 30, "pose_completed": False},
        feature_rows=[], yoga_scores=[], annotated_video=b"retained-download",
        frame_count=300, source_fps=30, processing_seconds=1,
    )
    app = AppTest.from_file(str(ROOT / "app/pages/3_Video_Analysis.py"), default_timeout=10)
    app.session_state["user_id"] = "user-a"
    app.session_state["video_analysis_result"] = {
        "owner": owner, "result": result, "saved_session_id": None, "save_error": None,
    }
    return app, result


def test_yoga_result_and_download_survive_rerun(authenticated_page, monkeypatch):
    save = Mock(return_value=42)
    monkeypatch.setattr(db, "save_workout", save)
    app, result = video_page()
    app.run()
    assert not app.exception
    assert len(app.metric) == 4
    assert app.metric[1].value == "0.0s"
    assert app.session_state["video_analysis_result"]["result"].annotated_video == b"retained-download"
    app.run()
    assert not app.exception
    assert app.session_state["video_analysis_result"]["result"].workout_id == result.workout_id
    save.assert_not_called()


def test_save_failure_can_retry_same_workout_without_reanalysis(authenticated_page, monkeypatch):
    save = Mock(side_effect=[RuntimeError("network unavailable"), 42])
    monkeypatch.setattr(db, "save_workout", save)
    app, result = video_page()
    app.run()
    next(button for button in app.button if button.label == "Save / Retry to History").click().run()
    assert not app.exception
    assert app.session_state["video_analysis_result"]["saved_session_id"] is None
    assert any("saving failed" in message for message in authenticated_page)
    next(button for button in app.button if button.label == "Save / Retry to History").click().run()
    assert not app.exception
    assert app.session_state["video_analysis_result"]["saved_session_id"] == 42
    assert save.call_count == 2
    assert save.call_args_list[0].args[-1] == save.call_args_list[1].args[-1] == result.workout_id
    app.run()
    assert save.call_count == 2


def test_other_accounts_retained_results_are_discarded(authenticated_page):
    app, _ = video_page(owner="other-account")
    app.run()
    assert not app.exception
    assert "video_analysis_result" not in app.session_state
    assert not app.metric


def test_nutrition_never_defaults_unspecified_sex_to_male(authenticated_page, monkeypatch):
    monkeypatch.setattr(db, "get_user_profile", lambda user_id: {})
    save = Mock(return_value=True)
    monkeypatch.setattr(db, "update_user_profile", save)
    app = AppTest.from_file(str(ROOT / "app/pages/4_Nutrition.py"), default_timeout=10)
    app.session_state["user_id"] = "user-a"
    app.run()
    assert not app.exception
    assert app.selectbox[0].value == "not specified"
    app.button[0].click().run()
    assert not app.exception
    save.assert_not_called()
    assert any("formula coefficient" in message for message in authenticated_page)


def test_nutrition_failed_save_reports_calculated_but_not_saved(authenticated_page, monkeypatch):
    monkeypatch.setattr(db, "get_user_profile", lambda user_id: {})
    monkeypatch.setattr(db, "update_user_profile", Mock(side_effect=RuntimeError("offline")))
    app = AppTest.from_file(str(ROOT / "app/pages/4_Nutrition.py"), default_timeout=10)
    app.session_state["user_id"] = "user-a"
    app.run()
    app.selectbox[0].set_value("male")
    app.button[0].click().run()
    assert not app.exception
    assert len(app.metric) == 4
    assert any("not saved" in message for message in authenticated_page)
    assert "Profile saved." not in authenticated_page


def test_legacy_unsupported_profile_does_not_crash_widgets(authenticated_page, monkeypatch):
    monkeypatch.setattr(db, "get_user_profile", lambda user_id: {
        "weight_kg": 500, "height_cm": None, "age": 10, "sex": "other",
        "fitness_goal": "obsolete-goal", "activity_level": "unknown",
    })
    app = AppTest.from_file(str(ROOT / "app/pages/4_Nutrition.py"), default_timeout=10)
    app.session_state["user_id"] = "user-a"
    app.run()
    assert not app.exception
    assert any("saved profile" in message for message in authenticated_page)
