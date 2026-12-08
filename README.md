# Churn Prediction Service: a production-grade ML service

AI381 Machine Learning Operations, Project Part 1, Group 28.

A FastAPI service that predicts whether a customer will churn. It is tested, packaged in a hardened
Docker image, trained and gated with MLflow, built and scanned by CI, and deployed to minikube by
GitOps (Argo CD).

```mermaid
flowchart LR
    dev[Pull request] --> ci[CI: lint, 33 tests] --> gate[MLflow train + promotion gate]
    gate --> main[merge to main] --> build[build, smoke test, Trivy scan] --> ghcr[(GHCR image :sha)]
    ghcr --> bump[GitOps: bump tag in k8s/] --> argo[Argo CD] --> k8s[minikube: 2 pods + probes]
```

Full diagram: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## One-command start

```bash
docker compose up --build
```

Then open http://localhost:8000/docs, or:

```bash
curl localhost:8000/health
curl -X POST localhost:8000/predict -H "Content-Type: application/json" -d @sample_request.json
```

```json
{"status": "ok", "model_version": "a1b2c3d"}
{"churn_probability": 0.71, "will_churn": true, "model_version": "a1b2c3d"}
```

## API

| Method | Path | What it does |
|---|---|---|
| GET | `/health` | `200` with the model version when the model is loaded, `503` otherwise (used by Kubernetes probes) |
| POST | `/predict` | Churn probability for one customer |
| GET | `/docs` | Interactive OpenAPI documentation |

`/predict` input (anything else, a missing field or an out-of-range value is a `422`):

| Field | Type | Allowed |
|---|---|---|
| `tenure_months` | int | 0 to 120 |
| `monthly_charges` | float | over 0, up to 500 |
| `support_calls` | int | 0 to 50 |
| `contract` | string | `month-to-month`, `one-year`, `two-year` |
| `internet_service` | string | `fiber`, `dsl`, `none` |

## Develop locally (Python 3.12)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m src.train.train          # baseline model in models/
pytest                             # 33 tests
uvicorn src.app.main:app --reload
```

## Train, track and promote (MLflow)

```bash
pip install -r requirements-train.txt
python -m src.train.train_mlflow   # 3 candidates, each an MLflow run
python -m src.train.promote        # the gate: only a better model becomes the champion
mlflow ui --backend-store-uri sqlite:///mlflow.db
```

Rules and results: [docs/MLOPS.md](docs/MLOPS.md).

## Deploy to minikube

```bash
./scripts/deploy_minikube.sh       # build inside minikube and apply k8s/
./scripts/smoke_test.sh            # /health and /predict through the service
./scripts/chaos_test.sh            # kill a pod, watch the service recover
```

GitOps with Argo CD, rollback and incident steps: [RUNBOOK.md](RUNBOOK.md). Cost: [COST.md](COST.md).
On Windows, run the scripts in Git Bash or WSL.

## Repository layout

```
src/app/main.py            FastAPI service (validation, startup model load, logging)
src/schema.py              the data contract shared by training, API and tests
src/train/train.py         baseline training (used by tests and the Dockerfile)
src/train/train_mlflow.py  candidates tracked in MLflow
src/train/promote.py       promotion gate + MLflow Model Registry
artifacts/                 the current champion model, exported by the gate
tests/                     33 pytest tests (API, data, model, gate, manifests)
Dockerfile                 multi-stage, pinned, non-root, healthcheck
.github/workflows/         ci.yml, train.yml (gate), gitops.yml
k8s/                       Kustomize manifests (the GitOps source of truth), Argo CD app
scripts/                   deploy, smoke test, chaos test, Argo CD install
```

## Team

| Part | Owner | Files |
|---|---|---|
| 1. Service, tests, Docker | Member 1 | `src/app`, `src/schema.py`, `src/train/train.py`, `tests/test_api.py`, `tests/test_model.py`, `Dockerfile`, `README.md` |
| 2. CI, MLflow, promotion gate | Member 2 | `.github/workflows/ci.yml`, `train.yml`, `src/train/train_mlflow.py`, `src/train/promote.py`, `artifacts/`, `docs/MLOPS.md` |
| 3. Kubernetes, GitOps, operations | Member 3 | `k8s/`, `.github/workflows/gitops.yml`, `scripts/`, `RUNBOOK.md`, `COST.md`, `docs/ARCHITECTURE.md` |
