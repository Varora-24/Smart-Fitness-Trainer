"""Train only on independently reviewed reps, evaluating on held-out people.

Run ``python -m core.ml.train_model`` after adding ``expert_label``
(``good_rep``/``bad_rep``), ``label_source=expert`` and ``participant_id`` to
reviewed feature rows. Automatically generated ``rep_label`` is never a target.
"""
from pathlib import Path

import numpy as np
import pandas as pd

from core.utils.config import DATASET_CSV_PATH, MODEL_SKOPS_PATH

FEATURE_COLS = ["symmetry", "range_of_motion", "posture", "control"]
LABEL_COL = "expert_label"
FEATURE_SCHEMA = 1


def load_data(path: str) -> tuple:
    """Reject self-labels, missing provenance, invalid metrics and tiny datasets."""
    if not Path(path).is_file():
        raise ValueError(f"Dataset not found: {path}. Collect and independently review reps first.")
    frame = pd.read_csv(path)
    required = {*FEATURE_COLS, LABEL_COL, "label_source", "participant_id"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"Training requires expert review columns; missing: {', '.join(sorted(missing))}")
    if len(frame) < 20:
        raise ValueError("At least 20 independently reviewed reps are required")
    if frame[list(required)].isna().any().any():
        raise ValueError("Training columns must not contain missing values")
    if not frame["label_source"].eq("expert").all():
        raise ValueError("Only expert labels may train the model; rule/model labels are excluded")
    if not frame[LABEL_COL].isin(["good_rep", "bad_rep"]).all():
        raise ValueError("expert_label must be good_rep or bad_rep")
    groups = frame["participant_id"].astype(str).str.strip().to_numpy()
    if any(not group for group in groups) or len(set(groups)) < 5:
        raise ValueError("At least five distinct, non-empty participant IDs are required")
    try:
        features = frame[FEATURE_COLS].to_numpy(dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError("Features must be numeric") from exc
    if not np.isfinite(features).all() or (features < 0).any() or (features > 100).any():
        raise ValueError("Features must be finite scores in the range 0..100")
    labels = frame[LABEL_COL].to_numpy()
    if set(labels) != {"good_rep", "bad_rep"} or min(pd.Series(labels).value_counts()) < 5:
        raise ValueError("At least five expert examples of each quality class are required")
    return features, labels, groups


def group_holdout(labels: np.ndarray, groups: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Find a deterministic participant-disjoint split with both quality classes."""
    labels, groups = np.asarray(labels), np.asarray(groups)
    if len(labels) != len(groups):
        raise ValueError("Each label needs a participant ID")
    unique = np.unique(groups)
    if len(unique) < 5:
        raise ValueError("At least five participants are required for a held-out evaluation")
    rng = np.random.default_rng(42)
    holdout_count = max(1, int(np.ceil(len(unique) * 0.2)))
    for _ in range(1000):
        held_out = rng.choice(unique, holdout_count, replace=False)
        test_mask = np.isin(groups, held_out)
        train_idx, test_idx = np.flatnonzero(~test_mask), np.flatnonzero(test_mask)
        if set(labels[train_idx]) == {"good_rep", "bad_rep"} and set(labels[test_idx]) == {"good_rep", "bad_rep"}:
            return train_idx, test_idx
    raise ValueError("Cannot hold out whole participants with both classes; collect more balanced reviewed data")


def train(features: np.ndarray, labels: np.ndarray, groups: np.ndarray):
    train_idx, test_idx = group_holdout(labels, groups)
    # Native sklearn dependencies load only when explicitly training a model.
    from sklearn.ensemble import GradientBoostingClassifier
    from sklearn.metrics import classification_report, accuracy_score

    target = np.array([1 if label == "good_rep" else 0 for label in labels])
    model = GradientBoostingClassifier(n_estimators=150, learning_rate=0.1, max_depth=3, random_state=42)
    model.fit(features[train_idx], target[train_idx])
    predictions = model.predict(features[test_idx])
    print(f"[train] Held-out participant accuracy: {accuracy_score(target[test_idx], predictions):.3f}")
    print(classification_report(target[test_idx], predictions, labels=[0, 1],
                                target_names=["bad_rep", "good_rep"], zero_division=0))
    model._training_metadata = {
        "label_source": "expert", "feature_schema": FEATURE_SCHEMA,
        "feature_columns": FEATURE_COLS, "group_column": "participant_id",
        "train_participants": len(set(groups[train_idx])),
        "test_participants": len(set(groups[test_idx])),
        "train_rows": len(train_idx), "test_rows": len(test_idx),
    }
    return model


def save_model(model, path: str) -> None:
    import skops.io as sio
    sio.dump(model, path)
    print(f"[train] Model saved -> {path}")


def main() -> None:
    try:
        features, labels, groups = load_data(DATASET_CSV_PATH)
        save_model(train(features, labels, groups), MODEL_SKOPS_PATH)
    except ValueError as exc:
        raise SystemExit(f"[train] {exc}") from exc


if __name__ == "__main__":
    main()
