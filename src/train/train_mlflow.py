"""Train several candidate models and record every run in MLflow.

    python -m src.train.train_mlflow                 # uses data/churn_v1.csv
    DATA_FILE=data/churn_v2.csv python -m src.train.train_mlflow
    mlflow ui --backend-store-uri sqlite:///mlflow.db   # look at the runs: http://localhost:5000

Each candidate becomes one MLflow run that records:
  parameters  which model and which settings       metrics   AUC, F1, precision, recall, p95 latency, size
  data hash   which exact data file it learned from  tags      which batch and which commit produced it
  the model   with its signature (inputs/outputs), so it can be registered and served later
All runs trained together share a "batch" tag; the promotion gate picks the best of a batch.
"""

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

import joblib
import mlflow
import numpy as np
import pandas as pd
from mlflow.models import infer_signature
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score

from src import schema
from src.train.train import SEED, build_pipeline, split

EXPERIMENT = "churn"
TRACKING_URI = os.getenv("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db")
DATA_FILE = os.getenv("DATA_FILE", "data/churn_v1.csv")
BATCH = os.getenv("BATCH", os.getenv("GIT_SHA", "local")[:7])

# skops (MLflow's safe model format) only loads the types it is told to trust: our own trees.
TRUSTED_TYPES = [
    "sklearn.tree._tree.Tree",
    "sklearn.ensemble._hist_gradient_boosting.predictor.TreePredictor",
]

# Three different model families, so the comparison is a real choice (see docs/MLOPS.md).
CANDIDATES = {
    "logreg_balanced": LogisticRegression(max_iter=1000, class_weight="balanced"),
    "random_forest_balanced": RandomForestClassifier(
        n_estimators=200, max_depth=6, class_weight="balanced", random_state=SEED
    ),
    "hist_gboost_balanced": HistGradientBoostingClassifier(
        max_depth=3, learning_rate=0.05, class_weight="balanced", random_state=SEED
    ),
}


def p95_latency_ms(model, X: pd.DataFrame, n: int = 200) -> float:
    """How long one prediction takes, the way the API does it: one row at a time."""
    times = []
    for i in range(n):
        row = X.iloc[[i % len(X)]]
        start = time.perf_counter()
        model.predict_proba(row)
        times.append((time.perf_counter() - start) * 1000)
    return float(np.percentile(times, 95))


def size_kb(model) -> float:
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "m.joblib"
        joblib.dump(model, path)
        return path.stat().st_size / 1024


def evaluate(model, X_te: pd.DataFrame, y_te: pd.Series) -> dict:
    proba = model.predict_proba(X_te)[:, 1]
    pred = proba >= 0.5
    return {
        "auc": roc_auc_score(y_te, proba),
        "f1": f1_score(y_te, pred),
        "precision": precision_score(y_te, pred, zero_division=0),
        "recall": recall_score(y_te, pred),
        "p95_latency_ms": p95_latency_ms(model, X_te),
        "size_kb": size_kb(model),
    }


def main() -> None:
    mlflow.set_tracking_uri(TRACKING_URI)
    mlflow.set_experiment(EXPERIMENT)

    df = schema.validate(pd.read_csv(DATA_FILE))
    X_tr, X_te, y_tr, y_te = split(df)
    data_sha = hashlib.sha256(Path(DATA_FILE).read_bytes()).hexdigest()[:12]

    for name, clf in CANDIDATES.items():
        model = build_pipeline(clf).fit(X_tr, y_tr)
        metrics = evaluate(model, X_te, y_te)

        with mlflow.start_run(run_name=name) as run:
            mlflow.log_param("model", name)
            mlflow.log_params({f"clf__{k}": v for k, v in clf.get_params().items()})
            mlflow.log_param("data_file", DATA_FILE)
            mlflow.log_param("data_sha256", data_sha)  # proves which exact data the model learned from
            mlflow.log_param("n_train_rows", len(X_tr))
            mlflow.set_tags({"batch": BATCH, "git_sha": os.getenv("GIT_SHA", "local")})
            mlflow.log_metrics({k: round(float(v), 4) for k, v in metrics.items()})

            info = mlflow.sklearn.log_model(
                model,
                name="model",
                signature=infer_signature(X_te, model.predict_proba(X_te)[:, 1]),
                input_example=X_te.head(3),
                skops_trusted_types=TRUSTED_TYPES,
            )
            mlflow.set_tag("model_uri", info.model_uri)

        print(
            f"{name:24s} run {run.info.run_id[:8]}  auc {metrics['auc']:.3f}  f1 {metrics['f1']:.3f}  "
            f"p95 {metrics['p95_latency_ms']:.2f} ms  size {metrics['size_kb']:.0f} KB"
        )

    print(json.dumps({"batch": BATCH, "experiment": EXPERIMENT, "data_sha256": data_sha}))


if __name__ == "__main__":
    main()
