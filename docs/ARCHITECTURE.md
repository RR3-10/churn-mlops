# Architecture

## Delivery pipeline: from a commit to a running pod

```mermaid
flowchart TB
    subgraph dev[Developer]
        code[code / data / model change] --> pr[Pull request]
    end

    subgraph gha[GitHub Actions]
        pr --> ci["ci.yml / test<br/>ruff + 33 pytest tests"]
        pr --> gate["train.yml<br/>3 MLflow runs -> promotion gate"]
        gate -->|BLOCKED: red, no merge| pr
        ci --> merge[merge to main]
        gate -->|PROMOTED: champion in artifacts/| merge
        merge --> build["ci.yml / build<br/>docker build (GIT_SHA)<br/>smoke test /health + /predict"]
        build --> trivy["Trivy scan<br/>fail on fixable CRITICAL"]
        trivy --> push["push ghcr.io/owner/repo:sha"]
        push --> bump["gitops.yml<br/>commit new tag to k8s/kustomization.yaml"]
    end

    subgraph reg[Registries]
        ghcr[(GHCR images)]
        mlflow[(MLflow tracking +<br/>Model Registry)]
    end
    push --> ghcr
    gate -.-> mlflow

    subgraph cluster[minikube]
        argo[Argo CD<br/>watches k8s/ on main] --> deploy
        subgraph ns[namespace churn]
            svc[Service NodePort 30080] --> deploy
            deploy["Deployment churn-api<br/>2 replicas, rolling update<br/>startup/readiness/liveness probes<br/>CPU/memory requests + limits"]
        end
    end
    bump --> argo
    ghcr -->|image pull| deploy
    user[Client] -->|POST /predict| svc
```

## Inside one pod

```mermaid
flowchart LR
    req[request] --> val[Pydantic validation<br/>422 if invalid] --> feat[schema.FEATURES<br/>DataFrame] --> model["sklearn Pipeline<br/>(scaler + one-hot + model)<br/>loaded once at startup"] --> resp[churn_probability,<br/>will_churn, model_version]
```

## Design decisions

| Decision | Why | Trade-off |
|---|---|---|
| Model baked into the image | The image is the unit of release: the same tag always has the same model, so rollback is one step | A new model needs a new image build |
| Champion kept in Git (`artifacts/`) | A CI runner forgets everything, and Git gives history and review | Binary file in Git (small: ~100 KB) |
| Gate on F1 with an AUC guardrail and a latency budget | Matches the business cost of both errors and keeps the API fast | F1 depends on the 0.5 threshold |
| GitOps with Argo CD | The cluster always equals Git; every deploy is a commit; self-heal undoes manual changes | One more component to run |
| 2 replicas, `maxUnavailable: 0`, PDB | A pod can die, or a deploy can roll, without downtime | Twice the minimum resources |
| Non-root, read-only filesystem, dropped capabilities | A compromised container can do very little | `/tmp` needs an `emptyDir` |
| Image tag = commit SHA, never only `latest` | `/health` proves exactly which code and model is running | Tags are less readable |

---

# Part 2: the churn assistant (LLM agent)

## The whole system

```mermaid
flowchart LR
    user[Retention team<br/>English or Arabic] -->|POST /chat| agent

    subgraph ns[minikube, namespace churn, synced by Argo CD]
        subgraph agent[churn-agent, 2 pods - Part A]
            gin["guardrails.check_input<br/>limits, injection, PII redaction<br/>(Part B)"] --> cache{response cache<br/>hit?}
            cache -->|miss| ret["retrieval.search<br/>BM25 over knowledge/"]
            ret --> llm1["llm.chat step 1<br/>decide: tool or answer"]
            llm1 -->|tool call| ground["grounding check<br/>no invented values"]
            ground --> tool["tool.predict_churn"]
            tool --> pol["retrieval.policy<br/>offer for the risk level"]
            pol --> llm2["llm.chat step 2<br/>write the answer"]
            llm1 -->|no tool| fin
            llm2 --> fin["finish: language check,<br/>real probability in front"]
            fin --> gout["guardrails.check_output<br/>PII, prompt leak"]
        end
        ollama[("Ollama<br/>qwen2.5:3b<br/>model volume")]
        api["churn-api, 2 pods<br/>(Project Part 1)<br/>POST /predict"]
        jaeger[("Jaeger<br/>traces")]
        llm1 & llm2 -.->|/api/chat| ollama
        tool -->|HTTP| api
    end

    agent -.->|OTLP spans| jaeger
    prom[Prometheus<br/>SLO + drift rules] -->|scrape /metrics| agent
    prom --> graf[Grafana dashboard<br/>golden signals, tokens, drift]
    prom --> am[Alertmanager<br/>burn-rate alerts]
```

Parts: **A** = agent, tool, knowledge, Ollama and agent manifests, image. **B** = guardrails, golden set,
eval gate in CI. **C** = telemetry (traces + metrics), Jaeger, Prometheus/Grafana, SLO, drift, cost, memo.

## Delivery: how a change reaches the cluster

```mermaid
flowchart TB
    pr[Pull request] --> ci["ci.yml: ruff + pytest<br/>(no LLM: fake model)"]
    pr --> ev["eval.yml: golden set, 25 cases<br/>REAL qwen2.5:3b + REAL churn-api"]
    pr --> tr["train.yml: model gate<br/>(only if model files change)"]
    ev -->|BLOCKED: pass rate dropped,<br/>or any injection/PII case failed| pr
    ci & ev --> main[merge to main]
    main --> build["ci.yml build: churn-api AND churn-agent images<br/>smoke tests, Trivy gate, push to GHCR :sha"]
    build --> bump["gitops.yml: both tags into k8s/kustomization.yaml"]
    bump --> argo["Argo CD: app churn-api (k8s/)<br/>app churn-monitoring (k8s/monitoring/)"]
```

## Design decisions (Part 2)

| Decision | Why | Trade-off |
|---|---|---|
| Ollama in the cluster, model in a volume, pulled by an init container | Everything is deployed by Argo CD from Git; the model is downloaded once, not on every restart | ~3 GiB RAM; a ReadWriteOnce volume means one Ollama pod (`Recreate`) |
| Tool calling **and** RAG | Predictions must come from the real model (`/predict`), policy answers from our documents, never from the LLM's memory | Two LLM calls for a prediction (~20 s on CPU) |
| BM25 retrieval, no vector database | 13 short sections; keyword search is fast, free, explainable, and works for Arabic with bilingual sections | Weaker on paraphrases than embeddings |
| Grounding check before the tool | Measured: the 3B model invented 4 of 5 customer fields when the user gave one | A value written as words ("five years") is asked for again |
| Language and probability fixed in code | Measured: the model sometimes answered Arabic in English/Chinese and rounded or dropped the probability | One extra LLM call when the language is wrong |
| Guardrails before the LLM (regex, not another LLM) | Microseconds, deterministic, testable; blocked requests cost 0 tokens | A new attack phrasing needs a new pattern (and a test) |
| Eval gate with a real LLM in CI | Unit tests with a fake LLM cannot see prompt or model regressions; the golden set can | ~5 minutes per PR |
| Settings in a hashed ConfigMap (`agent-config.env`) | A settings change in Git restarts the pods; CI evaluates the same values | A restart for every settings change |
| Jaeger with in-memory storage | One small pod, enough to debug the last hours | Traces are lost when the pod restarts |
