"""The promotion gate: only a better model becomes the champion.

    python -m src.train.promote                       # best of this batch vs artifacts/champion.json
    python -m src.train.promote --champion-file X     # CI: judge against the champion on main

How it decides (the rules are in decide() and explained in docs/MLOPS.md):
  1. Keep only the batch's candidates that are fast enough (p95 latency within budget).
  2. Of those, take the one with the best F1.
  3. Promote only if it beats the champion's F1 by at least MIN_GAIN and its AUC did not
     drop by more than MAX_AUC_DROP. No champion yet: the first good candidate is promoted.
Promote = register the model in the MLflow Model Registry, point the alias "champion" at it,
and export it to artifacts/ (that is what the Dockerfile packages into the image).
Blocked = exit code 1, so the CI run goes red and the model never ships.
"""

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

REGISTERED_NAME = "churn-model"
ARTIFACTS = Path("artifacts")
CHAMPION_FILE = ARTIFACTS / "champion.json"

LATENCY_BUDGET_MS = 50.0  # one prediction must stay well under our 200 ms API target
MIN_GAIN = 0.01  # at least +1 F1 point, so we never redeploy for noise
MAX_AUC_DROP = 0.02  # guardrail: a better F1 must not come from a much worse ranking
QUALITY_FLOOR_F1 = 0.50  # even the first champion must be useful


def decide(candidate: dict, champion: dict | None) -> tuple[bool, str]:
    """Pure decision rule (no MLflow), so it is easy to test. Returns (promote?, reason)."""
    if candidate["p95_latency_ms"] > LATENCY_BUDGET_MS:
        return False, f"p95 latency {candidate['p95_latency_ms']:.1f} ms is over the {LATENCY_BUDGET_MS} ms budget"
    if candidate["f1"] < QUALITY_FLOOR_F1:
        return False, f"F1 {candidate['f1']:.3f} is under the quality floor {QUALITY_FLOOR_F1}"
    if champion is None:
        return True, "no champion yet: the first good candidate is promoted"
    if candidate["f1"] < champion["f1"] + MIN_GAIN:
        return False, f"F1 {candidate['f1']:.3f} is not {MIN_GAIN} better than the champion's {champion['f1']:.3f}"
    if candidate["auc"] < champion["auc"] - MAX_AUC_DROP:
        return False, f"AUC fell from {champion['auc']:.3f} to {candidate['auc']:.3f}"
    return True, f"F1 {champion['f1']:.3f} -> {candidate['f1']:.3f}"


def pick_best(candidates: list[dict]) -> dict | None:
    """Best F1 among the candidates inside the latency budget."""
    fast = [c for c in candidates if c["p95_latency_ms"] <= LATENCY_BUDGET_MS]
    return max(fast, key=lambda c: c["f1"]) if fast else None


def batch_candidates(batch: str) -> list[dict]:
    import mlflow

    runs = mlflow.search_runs(experiment_names=["churn"], filter_string=f"tags.batch = '{batch}'", output_format="list")
    return [
        {
            "run_id": r.info.run_id,
            "model": r.data.params["model"],
            "f1": r.data.metrics["f1"],
            "auc": r.data.metrics["auc"],
            "p95_latency_ms": r.data.metrics["p95_latency_ms"],
            "data_file": r.data.params["data_file"],
            "data_sha256": r.data.params["data_sha256"],
            "model_uri": r.data.tags["model_uri"],
        }
        for r in runs
    ]


def promote(candidate: dict) -> dict:
    import joblib
    import mlflow
    from mlflow import MlflowClient

    version = mlflow.register_model(candidate["model_uri"], REGISTERED_NAME)
    MlflowClient().set_registered_model_alias(REGISTERED_NAME, "champion", version.version)
    model = mlflow.sklearn.load_model(f"models:/{REGISTERED_NAME}@champion")

    ARTIFACTS.mkdir(exist_ok=True)
    joblib.dump(model, ARTIFACTS / "model.joblib")
    meta = {
        "model_version": os.getenv("GIT_SHA", "local")[:7],  # the Dockerfile writes the image's commit here
        "model": candidate["model"],
        "mlflow_run_id": candidate["run_id"],
        "mlflow_model_version": int(version.version),
        "data_file": candidate["data_file"],
        "data_sha256": candidate["data_sha256"],
        "f1": round(candidate["f1"], 3),
        "auc": round(candidate["auc"], 3),
        "p95_latency_ms": round(candidate["p95_latency_ms"], 2),
        "promoted_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    (ARTIFACTS / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
    CHAMPION_FILE.write_text(json.dumps(meta, indent=2) + "\n")
    return meta


def main() -> int:
    import mlflow

    ap = argparse.ArgumentParser(description="Promotion gate")
    ap.add_argument("--batch", default=os.getenv("BATCH", os.getenv("GIT_SHA", "local")[:7]))
    ap.add_argument("--champion-file", type=Path, default=CHAMPION_FILE, help="the champion to beat")
    a = ap.parse_args()

    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db"))
    candidates = batch_candidates(a.batch)
    if not candidates:
        print(f"No runs for batch '{a.batch}'. Run python -m src.train.train_mlflow first.")
        return 2

    best = pick_best(candidates)
    if best is None:
        print(f"BLOCKED: no candidate is within the {LATENCY_BUDGET_MS} ms latency budget.")
        return 1
    champion = json.loads(a.champion_file.read_text()) if a.champion_file.exists() else None

    print(f"candidate: {best['model']}  f1 {best['f1']:.3f}  auc {best['auc']:.3f}")
    if champion:
        print(f"champion:  {champion['model']}  f1 {champion['f1']:.3f}  auc {champion['auc']:.3f}")

    ok, reason = decide(best, champion)
    if not ok:
        print(f"BLOCKED: {reason}")
        return 1
    meta = promote(best)
    print(f"PROMOTED: {meta['model']} is the champion (registry version {meta['mlflow_model_version']}). {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
