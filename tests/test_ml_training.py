import numpy as np
import pandas as pd
import pytest

from core.ml.train_model import FEATURE_COLS, group_holdout, load_data


def reviewed_frame():
    return pd.DataFrame([
        {**{name: 80 if label == "good_rep" else 30 for name in FEATURE_COLS},
         "expert_label": label, "label_source": "expert", "participant_id": f"p{person}"}
        for person in range(5) for _ in range(3) for label in ("good_rep", "bad_rep")
    ])


def test_training_requires_independent_expert_labels(tmp_path):
    frame = reviewed_frame().rename(columns={"expert_label": "rep_label"})
    path = tmp_path / "rules.csv"
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match="expert"):
        load_data(str(path))


def test_model_labels_rejected_even_if_columns_present(tmp_path):
    frame = reviewed_frame()
    frame.loc[0, "label_source"] = "model"
    path = tmp_path / "mixed.csv"
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match="Only expert"):
        load_data(str(path))


def test_participants_cannot_leak_between_train_and_holdout(tmp_path):
    path = tmp_path / "reviewed.csv"
    reviewed_frame().to_csv(path, index=False)
    features, labels, groups = load_data(str(path))
    train, test = group_holdout(labels, groups)
    assert features.shape == (30, 4)
    assert not set(groups[train]) & set(groups[test])
    assert set(labels[train]) == set(labels[test]) == {"good_rep", "bad_rep"}


def test_single_class_and_nonfinite_features_rejected(tmp_path):
    frame = reviewed_frame()
    frame["expert_label"] = "good_rep"
    path = tmp_path / "invalid.csv"
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match="each quality class"):
        load_data(str(path))
    frame = reviewed_frame()
    frame["posture"] = frame["posture"].astype(float)
    frame.loc[0, "posture"] = np.inf
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match="finite"):
        load_data(str(path))
