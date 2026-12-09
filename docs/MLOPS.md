# Training, tracking and the promotion gate

## What is tracked

`python -m src.train.train_mlflow` trains three candidates on the same split and logs each as one MLflow
run in the experiment `churn`:

| Logged | Why |
|---|---|
| Parameters (model, every hyperparameter) | Re-create any run exactly |
| `data_file`, `data_sha256` | Prove which exact data a model learned from. A file can change without its name changing |
| Metrics: AUC, F1, precision, recall, p95 latency, size | Quality and cost of serving |
| Tags: `batch`, `git_sha` | Runs trained together are compared together; link a model to the code |
| The model, with its signature and an input example | It can be registered and loaded later |

Tracking store: `sqlite:///mlflow.db` (set `MLFLOW_TRACKING_URI` to use a server instead).

## The candidates

| Candidate | Why it is here |
|---|---|
| `logreg_balanced` | Simple, fast, explainable baseline |
| `random_forest_balanced` | Non-linear, robust, no scaling needed |
| `hist_gboost_balanced` | Usually the strongest on tabular data, still small and fast |

All use `class_weight="balanced"`, because only about 25% of customers churn. Without it a model can
look accurate by predicting "no churn" for everyone.

Results on `churn_v1.csv` (20% hold-out, seed 42):

| Candidate | AUC | F1 | p95 latency | Size |
|---|---|---|---|---|
| logreg_balanced | 0.797 | 0.589 | 6 ms | 4 KB |
| random_forest_balanced | 0.773 | 0.566 | 19 ms | 1.6 MB |
| hist_gboost_balanced | 0.767 | **0.590** | 8 ms | 100 KB |

## The gate rules (`src/train/promote.py`)

1. Only candidates with **p95 latency ≤ 50 ms** per prediction are considered.
2. The one with the **best F1** is the challenger. F1 is the main metric because both mistakes cost money:
   a missed churner is a lost customer, and a false alarm is a wasted discount.
3. It must reach the **quality floor of F1 ≥ 0.50**.
4. It must beat the champion's F1 by **at least 0.01**, so we never redeploy because of noise.
5. Its AUC must not drop by **more than 0.02**, so a better F1 cannot hide a worse model overall.

**Promoted** means: registered in the MLflow Model Registry as `churn-model`, alias `champion` moved to it,
exported to `artifacts/model.joblib`, with its numbers in `artifacts/champion.json`. The Dockerfile packages
that exact file. **Blocked** means exit code 1, so the CI run is red and nothing ships.

## How it runs

Locally:

```bash
pip install -r requirements-dev.txt -r requirements-train.txt
python -m src.train.train_mlflow
python -m src.train.promote
git add artifacts/ && git commit -m "Promote <model>: F1 x -> y"
```

In CI (`.github/workflows/train.yml`), on every pull request that touches training code, data or
`artifacts/`: train the candidates, then run the gate against the `champion.json` **on main**. The
MLflow database is uploaded as a build artifact, so every run can be inspected later.

## Verified behaviour

| Scenario | Result |
|---|---|
| No champion yet, train on v1 | PROMOTED `hist_gboost_balanced` (F1 0.590) |
| Train again on the same data | BLOCKED: F1 0.590 is not 0.01 better than 0.590 |
| Train on `churn_v2.csv` (renamed column handled by the schema) | BLOCKED: F1 0.557 is not 0.01 better than 0.590 |

To demonstrate a blocked model in CI, open a pull request that trains on worse data, for example run
the `train-and-gate` workflow manually with `data_file = data/churn_v2.csv`.

## Model rollback

The champion is a file in Git, so rolling back the model means `git revert` of the promotion commit. CI
then builds an image with the previous model. In the MLflow registry, move the alias back:
`MlflowClient().set_registered_model_alias("churn-model", "champion", <previous version>)`.
