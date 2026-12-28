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
