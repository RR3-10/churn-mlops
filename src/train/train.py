"""Train one baseline churn model and save it to models/.

    python -m src.train.train

This is the simple, no-MLflow training used by the tests and by the Dockerfile when
no promoted champion exists yet in artifacts/. The MLflow training with several
candidates and the promotion gate live in src/train/train_mlflow.py and scripts/promote.py.
"""

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from src import schema

SEED = 42


def preprocessing() -> ColumnTransformer:
    """Scale numbers, one-hot the categories. Unknown categories are ignored, not a crash."""
    return ColumnTransformer(
        [
            ("num", StandardScaler(), schema.NUMERIC),
            ("cat", OneHotEncoder(handle_unknown="ignore"), schema.CATEGORICAL),
        ]
    )


def build_pipeline(clf=None) -> Pipeline:
    if clf is None:
        clf = LogisticRegression(max_iter=1000, class_weight="balanced")
    return Pipeline([("prep", preprocessing()), ("clf", clf)])


def split(df: pd.DataFrame):
    X, y = df[schema.FEATURES], df[schema.TARGET]
    return train_test_split(X, y, test_size=0.2, random_state=SEED, stratify=y)


def train(data_path: Path, out_dir: Path) -> dict:
    df = schema.validate(pd.read_csv(data_path))
    X_tr, X_te, y_tr, y_te = split(df)
    model = build_pipeline().fit(X_tr, y_tr)

    proba = model.predict_proba(X_te)[:, 1]
    meta = {
        "model_version": os.getenv("GIT_SHA", "local")[:7],
        "model": "logreg_balanced (baseline)",
        "data_file": str(data_path),
        "auc": round(float(roc_auc_score(y_te, proba)), 3),
        "f1": round(float(f1_score(y_te, proba >= 0.5)), 3),
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, out_dir / "model.joblib")
    (out_dir / "metadata.json").write_text(json.dumps(meta, indent=2))
    return meta


def main() -> None:
    ap = argparse.ArgumentParser(description="Train the baseline churn model")
    ap.add_argument("--data", type=Path, default=Path("data/churn_v1.csv"))
    ap.add_argument("--out", type=Path, default=Path("models"))
    a = ap.parse_args()
    meta = train(a.data, a.out)
    print(f"Saved {a.out / 'model.joblib'}  auc={meta['auc']}  f1={meta['f1']}")


if __name__ == "__main__":
    main()
