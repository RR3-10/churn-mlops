"""Data contract and model tests."""

import pandas as pd
import pytest

from src import schema
from src.app.main import load_model
from src.train.train import train


def test_data_matches_contract():
    """Both data files pass the schema check (v2's renamed column is mapped back)."""
    for name in ("churn_v1.csv", "churn_v2.csv"):
        df = schema.validate(pd.read_csv(f"data/{name}"))
        assert set(schema.FEATURES + [schema.TARGET]) <= set(df.columns)
        assert set(df["contract"]) <= set(schema.CONTRACTS)
        assert set(df["internet_service"]) <= set(schema.INTERNET_SERVICES)


def test_missing_column_raises_clear_error():
    """A file without a needed column fails with a message that names the column."""
    df = pd.read_csv("data/churn_v1.csv").drop(columns=["support_calls"])
    with pytest.raises(schema.SchemaError, match="support_calls"):
        schema.validate(df)


def test_saved_model_loads_and_predicts(trained_model):
    """The saved model file opens and gives probabilities for every row."""
    model, meta = load_model(trained_model)
    X = pd.read_csv("data/churn_v1.csv").head(5)[schema.FEATURES]
    proba = model.predict_proba(X)[:, 1]
    assert len(proba) == 5 and ((proba >= 0) & (proba <= 1)).all()
    assert "model_version" in meta


def test_baseline_beats_random(tmp_path):
    """Quality floor: the baseline must be clearly better than a coin flip (AUC 0.5)."""
    meta = train("data/churn_v1.csv", tmp_path)
    assert meta["auc"] > 0.7
