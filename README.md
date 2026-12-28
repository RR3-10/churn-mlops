# Churn Prediction Service and Churn Assistant

AI381 Machine Learning Operations, Group 28. **Part 1:** a production-grade ML service (below).
**Part 2:** an LLM assistant on top of it, operated: [jump to Part 2](#project-part-2-the-churn-assistant-llm-agent).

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

## Team (Part 1)

| Part | Owner | Files |
|---|---|---|
| 1. Service, tests, Docker | Member 1 | `src/app`, `src/schema.py`, `src/train/train.py`, `tests/test_api.py`, `tests/test_model.py`, `Dockerfile`, `README.md` |
| 2. CI, MLflow, promotion gate | Member 2 | `.github/workflows/ci.yml`, `train.yml`, `src/train/train_mlflow.py`, `src/train/promote.py`, `artifacts/`, `docs/MLOPS.md` |
| 3. Kubernetes, GitOps, operations | Member 3 | `k8s/`, `.github/workflows/gitops.yml`, `scripts/`, `RUNBOOK.md`, `COST.md`, `docs/ARCHITECTURE.md` |

---

# Project Part 2: the churn assistant (LLM agent)

An assistant for the retention team. Ask in **English or Arabic**; it answers policy questions from the
company documents (RAG) and calls the **Part 1 `/predict` service as a tool** for customer risk. The LLM is
`qwen2.5:3b` served by **Ollama inside minikube**, deployed by **Argo CD**, evaluated in **CI** on a golden set,
protected by **guardrails**, traced in **Jaeger** and monitored in **Grafana** with an **SLO** and alerts.

```bash
curl -X POST $(minikube ip):30081/chat -H "Content-Type: application/json" \
  -d '{"message": "Customer: 3 months, 89.5 JOD a month, 4 support calls, month-to-month, fiber. Will they churn?"}'
```

```json
{"answer": "Churn probability: 95% (high risk). The retention team should call within 48 hours and offer a 25% discount for 6 months on a one-year or two-year contract.",
 "tool_calls": [{"name": "predict_churn", "result": {"churn_probability": 0.9539, "risk_level": "high"}}],
 "sources": ["retention_policy.md#Offers for high-risk customers"], "prompt_tokens": 2269, "completion_tokens": 112,
 "trace_id": "36b230c74eff04dcc9648170a787dad8"}
```

## What is where

| Requirement | Where | Proof |
|---|---|---|
| LLM served in minikube via Argo CD | `k8s/ollama.yaml`, `k8s/agent.yaml`, `k8s/agent-config.env` | Argo CD app `churn-api` |
| Agent calls `/predict` as a tool (+ RAG) | `src/agent/` (`agent.py`, `tools.py`, `retriever.py`), `knowledge/` | `tests/test_agent.py` (real Part 1 API) |
| Golden-set evaluation in CI that blocks a worse change | `eval/`, `.github/workflows/eval.yml` | measured: a worse prompt scored 60% and was **BLOCKED** |
| Guardrails: PII, prompt injection, input limits | `src/agent/guardrails.py`, `src/agent/grounding.py` | `tests/test_guardrails.py` (English + Arabic attacks) |
| Tracing of LLM, retrieval and tool calls | `src/agent/telemetry.py`, `k8s/monitoring/jaeger.yaml` | Jaeger: `agent.chat`, `retrieval.*`, `llm.chat`, `tool.predict_churn` |
| Grafana dashboard: golden signals, tokens, drift | `k8s/monitoring/agent-dashboard.json` (built by `monitoring/build_dashboard.py`) | 19 panels |
| SLO with an alert | `k8s/monitoring/slo-rules.yaml` | 99% of `/chat` succeed; multi-window burn-rate alerts |
| Cost with unit costs and a measured optimisation | [COST.md](COST.md#project-part-2-the-llm-assistant) | `scripts/measure_cost.py`, `scripts/load_test.py` |
| Model-selection memo (3 LLMs) | [docs/MODEL_MEMO.md](docs/MODEL_MEMO.md) | all numbers measured on the golden set |
| Architecture | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#part-2-the-churn-assistant-llm-agent) | |
| Operations, fault drill | [RUNBOOK.md](RUNBOOK.md#part-2-the-churn-assistant-llm-agent) | `scripts/fault_demo.sh` |

## Run it on a laptop (no Kubernetes)

```bash
docker compose up -d --build                         # churn-api :8000, ollama :11434, agent :8001
docker compose exec ollama ollama pull qwen2.5:3b    # first time only (~2 GB)
open http://localhost:8001/docs                      # or the curl above on port 8001
```

## Run it in minikube (GitOps)

See [RUNBOOK.md section 6](RUNBOOK.md#6-start-everything-once): `minikube start --cpus=4 --memory=8192`,
`./scripts/install_argocd.sh ...`, `./scripts/install_monitoring.sh`, `./scripts/smoke_test_agent.sh`.
With less than 12 GiB of RAM, run Ollama with Docker Compose next to the cluster (explained there).

## Develop and evaluate

```bash
pip install -r requirements-dev.txt
pytest                                    # all tests; the LLM is faked, no Ollama needed
# the golden set against a real LLM (needs Ollama with the model, and the Part 1 API on :8000):
MODEL_DIR=artifacts uvicorn src.app.main:app --port 8000 &
OLLAMA_URL=http://localhost:11434 CHURN_API_URL=http://localhost:8000 python -m eval.run_eval
python -m eval.gate eval/results.json     # PASSED or BLOCKED, as in CI
```

## Measured results (qwen2.5:3b, 4 CPUs, no GPU)

| Metric | Value |
|---|---|
| Golden set | **96%** (24/25); Arabic 9/9; injection and PII 100% |
| Latency | policy question ~6 s, prediction ~20 s (two LLM calls), p95 17.7 s |
| Cost | ~$0.47 per 1,000 questions on one B4s v2 VM ([COST.md](COST.md#project-part-2-the-llm-assistant)) |

## Team (Part 2)

| Part | Owner | Files |
|---|---|---|
| A. LLM serving and the agent | Rashed Moukattash | `src/agent/` (agent, llm, tools, retriever, grounding, cache, config, main), `knowledge/`, `Dockerfile.agent`, `k8s/ollama.yaml`, `k8s/agent.yaml`, `k8s/agent-config.env`, `docker-compose.yml`, CI and GitOps for two images, `tests/test_agent.py`, `tests/test_llm_manifests.py`, `tests/test_cache.py` |
| B. Evaluation and guardrails | Ibrahim Alzoubi | `src/agent/guardrails.py`, `eval/`, `.github/workflows/eval.yml`, `tests/test_guardrails.py`, `tests/test_eval.py` |
| C. Observability, SLO and cost | Mohammad | `src/agent/telemetry.py`, `k8s/monitoring/` (Jaeger, SLO, dashboard), `k8s/argocd/monitoring.yaml`, `monitoring/`, `scripts/` (monitoring, load test, cost, faults), `COST.md`, `docs/MODEL_MEMO.md`, `docs/ARCHITECTURE.md`, `RUNBOOK.md`, `tests/test_telemetry.py` |
