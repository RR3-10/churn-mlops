# Runbook: churn-api

Service: `churn-api` in namespace `churn`. Image: `ghcr.io/<owner>/<repo>:<sha7>`. Port 8000 (service port 80, NodePort 30080).
Health: `GET /health` gives `200 {"status":"ok","model_version":"<sha7>"}`.

## 0. Prerequisites (once)

- Docker Desktop, [minikube](https://minikube.sigs.k8s.io/docs/start/), kubectl. On Windows use Git Bash or WSL for the scripts.
- After the first CI push: GitHub, your profile, **Packages**, `<repo>`, **Package settings**, **Change visibility: Public**.
  Otherwise minikube cannot pull the image (`ErrImagePull`).

```bash
minikube start --cpus=2 --memory=4096
```

## 1. Deploy

### A. GitOps (normal way)

```bash
./scripts/install_argocd.sh https://github.com/<owner>/<repo>.git    # once
```

From then on a deploy is a merge to `main`: CI builds and pushes `:<sha7>`, `gitops.yml` commits the new tag
to `k8s/kustomization.yaml`, and Argo CD applies it within about 3 minutes. To apply at once:

```bash
kubectl -n argocd patch application churn-api --type merge -p '{"operation":{"sync":{}}}'
```

### B. Local, without a registry (development, demos)

```bash
./scripts/deploy_minikube.sh
```

### Verify any deploy

```bash
kubectl -n churn rollout status deployment/churn-api
kubectl -n churn get pods                 # 2/2 Running, READY 1/1
./scripts/smoke_test.sh                   # /health and /predict
curl $(minikube ip):30080/health          # or: minikube service churn-api -n churn --url
```

Check that `model_version` in `/health` equals the commit you meant to deploy.

## 2. Rollback

### Bad image or code (GitOps)

```bash
git log --oneline -- k8s/kustomization.yaml     # find the "deploy: churn-api <sha>" commit
git revert <that commit> && git push            # Argo CD rolls back to the previous tag
```

### Emergency (cluster first, Git right after)

```bash
kubectl -n argocd patch application churn-api --type merge -p '{"spec":{"syncPolicy":null}}'   # pause self-heal
kubectl -n churn rollout undo deployment/churn-api
kubectl -n churn rollout status deployment/churn-api
```

Then revert in Git and turn auto-sync back on (`kubectl apply -f k8s/argocd/application.yaml`, with the repo URL set).
Without pausing, Argo CD puts the bad version back, because Git still says so.

### Bad model (code fine)

Revert the promotion commit that changed `artifacts/`. CI builds an image with the previous champion. Also
move the MLflow alias back (see [docs/MLOPS.md](docs/MLOPS.md#model-rollback)).

## 3. Incidents

| Symptom | Check | Fix |
|---|---|---|
| Pod `CrashLoopBackOff` | `kubectl -n churn logs <pod> --previous` | Usually a broken image: roll back (section 2) |
| `ErrImagePull` / `ImagePullBackOff` | `kubectl -n churn describe pod <pod>` | GHCR package is private: make it public. Or wrong tag in `k8s/kustomization.yaml` |
| Pod not `READY`, `/health` 503 | logs say `no model found` | Image built without a model: check the Dockerfile step and `artifacts/` |
| `OOMKilled` | `kubectl -n churn describe pod <pod>` | Raise `limits.memory` in `k8s/deployment.yaml` through a pull request |
| Slow answers | `kubectl top pods -n churn` (`minikube addons enable metrics-server`) | Raise CPU limit or replicas in Git |
| Argo CD `OutOfSync` / `Degraded` | Argo CD UI, or `kubectl -n argocd get application churn-api` | Read the sync error; fix the manifest in Git |
| CI red at the Trivy gate | The CRITICAL CVE in the scan table | Bump the pinned base image or the package, then re-run |
| `train-and-gate` red, `BLOCKED` | The gate summary | Working as designed: the model is not better. Do not merge it |

## 4. Reliability check (run after every important change)

```bash
./scripts/chaos_test.sh
```

Expected: requests keep succeeding while one pod is deleted, and the deployment is back to 2 ready pods
within about 15 to 30 seconds.

## 5. Useful commands

```bash
kubectl -n churn get all
kubectl -n churn logs -l app=churn-api --tail=50 -f
kubectl -n churn rollout history deployment/churn-api
kubectl -n churn describe deployment churn-api
```

---

# Part 2: the churn assistant (LLM agent)

Services in namespace `churn`: `churn-agent` (2 pods, NodePort **30081**), `ollama` (1 pod, the LLM, model in a
10 GiB volume), `jaeger` (traces, UI on NodePort **30686**), and `churn-api` from Part 1 (the agent's tool).
Settings: `k8s/agent-config.env` (a change restarts the agent pods). Monitoring: Grafana on NodePort **30300**.

## 6. Start everything (once)

```bash
minikube start --cpus=4 --memory=8192            # the LLM needs ~3 GiB; Docker Desktop must allow 8 GiB+
./scripts/install_argocd.sh https://github.com/RR3-10/churn-mlops.git
kubectl -n churn rollout status deployment/ollama --timeout=900s    # first time: pulls the model (~2 GB)
./scripts/install_monitoring.sh                  # Prometheus + Grafana (helm, pinned) + Argo app churn-monitoring (Jaeger, SLO, dashboard)
./scripts/smoke_test_agent.sh                    # health, ready, a policy question, a prediction, an attack
```

After the first CI push of the agent, make the new package public too: GitHub, profile, **Packages**,
`churn-mlops-agent`, **Package settings**, **Change visibility: Public** (same as Part 1).

**Laptop with less than 12 GiB RAM?** Run Ollama next to the cluster instead of inside it:
`docker compose up -d ollama && docker compose exec ollama ollama pull qwen2.5:3b`, then in Git set
`OLLAMA_URL=http://host.minikube.internal:11434` in `k8s/agent-config.env` and remove `ollama.yaml` from
`k8s/kustomization.yaml`. Argo CD applies it; the agent works the same.

## 7. Open the tools

```bash
minikube service -n churn churn-agent --url          # assistant: <url>/docs
minikube service -n churn jaeger --url               # Jaeger (the "ui" port): service churn-agent
minikube service -n monitoring monitoring-grafana --url   # Grafana: admin / change-me-in-class, dashboard "Churn assistant"
kubectl -n argocd port-forward svc/argocd-server 8080:443 # Argo CD: apps churn-api and churn-monitoring
```

## 8. Follow one request (the trace)

Every `/chat` answer has a `trace_id`. In Jaeger, search service `churn-agent`, operation `POST /chat`
(or paste the id). A prediction looks like this (measured on 4 CPUs):

| Span | Time | What it tells you |
|---|---|---|
| `agent.chat` | 23.4 s | the whole answer; `guardrail.allowed`, redactions |
| `retrieval.search` | <1 ms | which knowledge sections were used |
| `llm.chat` (step 1) | 6.9 s | the model decides to call the tool; prompt/completion tokens |
| `tool.predict_churn` | 0.2 s | the Part 1 API call: arguments and result (probability, risk level) |
| `retrieval.policy` | <1 ms | the retention offer for that risk level |
| `llm.chat` (step 2) | 16.3 s | the model writes the answer (1,574 prompt tokens) |

The LLM is ~99% of the time. A slow answer is almost always more prompt tokens or a busy Ollama (CPU panel).

## 9. Incidents (Part 2)

### Part 2: the assistant is failing

| Symptom (dashboard / alert) | Trace shows | Cause | Fix |
|---|---|---|---|
| `/chat` returns 503, **ChurnAgentErrorBudgetFastBurn** | `agent.chat` red: `Ollama call failed` | Ollama pod down, OOMKilled or still pulling the model | `kubectl -n churn get pods -l app=ollama`, `describe` for OOMKilled (raise the limit in Git), `logs -c pull-model` |
| Answers say the prediction service is unavailable, **ChurnAgentToolFailing** | `tool.predict_churn` red: `ConnectError` | `churn-api` (Part 1) down | `kubectl -n churn get pods -l app=churn-api`; Part 1 runbook above |
| Tool errors `missing customer data` | `tool.ungrounded` attribute on the span | The user did not give all five fields (working as designed) or a model change invents values | Nothing, or check the eval of the last model change |
| p95 latency high, **ChurnAgentSlow** | long `llm.chat` spans, high `llm.prompt_tokens` | CPU saturated (Saturation panel at 4 cores), or a prompt/knowledge change made prompts longer | Fewer concurrent users, enable the cache (`CACHE_TTL_S`), smaller `RAG_TOP_K`, a GPU |
| Many `prompt_injection` blocks | `guardrail.allowed=false` | An attack, or a false positive on a real question | Read the blocked texts in the logs; adjust `src/agent/guardrails.py` with a test |
| Drift panels move (longer questions, more Arabic, mean churn probability far from 0.41) | | Users or customers changed | Add golden-set cases for the new kind of question; retrain the Part 1 model if predictions drift |

### Live fault drill (used in the demo)

```bash
./scripts/fault_demo.sh traffic 10   # some normal traffic first
./scripts/fault_demo.sh llm-down     # or api-down
#   -> Grafana: errors up, availability down; Jaeger: the red span names the broken component
./scripts/fault_demo.sh restore      # Argo CD self-heal brings it back from Git
```

## 10. Change the model, the prompt or the knowledge

Always through a pull request: the **llm-eval** workflow runs the 25-case golden set against the real model
and blocks the merge if the pass rate drops more than 5 points, falls under 80%, or any injection/PII case fails.
Then CI builds the image, GitOps bumps the tag, and Argo CD deploys it. Roll back with `git revert`, as in section 2.
