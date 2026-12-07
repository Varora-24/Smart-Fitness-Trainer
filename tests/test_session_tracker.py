import csv
import io

from core.data.session_tracker import WorkoutSession


def test_multi_exercise_export_is_private_opt_in_and_idempotent(tmp_path):
    session = WorkoutSession()
    for exercise in ("squats", "curls"):
        session.record_rep(exercise, 90, 0.2, True)
        session.add_feature_row({"exercise": exercise, "rep_score": 90, "rep_label": "good_rep",
                                 "symmetry": None, "duration_secs": 12,
                                 "moving_duration_secs": 2})
    rows = list(csv.DictReader(io.StringIO(session.csv_bytes().decode())))
    assert [row["exercise"] for row in rows] == ["squats", "curls"]
    assert all(row["workout_id"] == session.workout_id for row in rows)
    assert all(row["label_source"] == "rule" for row in rows)
    assert all(row["symmetry"] == "" and row["moving_duration_secs"] == "2" for row in rows)
    destination = tmp_path / "my_export.csv"
    session.export_csv(path=str(destination))
    session.export_csv(path=str(destination))
    assert len(list(csv.DictReader(destination.open()))) == 2


def test_finalization_freezes_time_and_records(monkeypatch):
    clock = [10.0]
    monkeypatch.setattr("core.data.session_tracker.time.monotonic", lambda: clock[0])
    session = WorkoutSession()
    session.start()
    clock[0] = 15
    session.record_rep("curls", 85, 0.2, True)
    snapshot = session.stop()
    clock[0] = 100
    session.record_rep("curls", 85, 0.2, True)
    session.add_feature_row({"exercise": "curls"})
    assert session.stop() == snapshot
    assert snapshot["duration_secs"] == 5
    assert session.total_reps == 1
    assert not session.feature_rows


def test_feature_snapshots_are_independent():
    session = WorkoutSession()
    row = {"exercise": "curls", "failed_gates": ["tempo"]}
    session.add_feature_row(row)
    row["failed_gates"].clear()
    snapshot = session.feature_rows
    snapshot[0]["failed_gates"].clear()
    assert session.feature_rows[0]["failed_gates"] == ["tempo"]


def test_media_clock_uses_monotone_source_time():
    session = WorkoutSession(media_clock=True)
    session.start()
    session.advance_media(30)
    session.advance_media(1)
    session.record_rep("curls", 85, 0.2, True)
    assert session.elapsed == 30
    assert session.reps_per_minute == 2
