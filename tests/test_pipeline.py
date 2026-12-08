import numpy as np
import pytest

import cloud_training_pipeline as p


@pytest.fixture(scope="module")
def df():
    return p.build_dataset(p.make_synthetic(rows_per_pair=3000))


def test_label_classes_present(df):
    assert len(np.unique(df["label"])) == 3


def test_single_class_fails_loudly(df):
    with pytest.raises(ValueError, match="label classes"):
        p.check_classes(df.assign(label=0))


def test_split_is_chronological(df):
    train, test = p.split_chronological(df, 0.2)
    assert len(test) > 0
    for pair, t in test.groupby("pair"):
        assert t["timestamp"].min() > train[train["pair"] == pair]["timestamp"].max()


@pytest.mark.parametrize("model_type", ["gradient_boosting", "random_forest"])
def test_model_types_run_end_to_end(tmp_path, model_type):
    metrics = p.run("t1", model_type, trials=2, out_dir=tmp_path, rows_per_pair=1500)
    assert (tmp_path / "t1_model.pkl").exists()
    assert (tmp_path / "t1_metrics.json").exists()
    assert metrics["synthetic"] is True


@pytest.mark.parametrize("bad", ["x; rm -rf /", "a b", "../x", ""])
def test_experiment_name_rejected(bad):
    with pytest.raises(ValueError):
        p.validate_name(bad)
