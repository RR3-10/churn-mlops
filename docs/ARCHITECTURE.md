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
