#!/usr/bin/env bash
# Deploy the API (Part 1) and the assistant (Part 2) to minikube from this checkout, with no registry needed.
#   ./scripts/deploy_minikube.sh
# (For the GitOps way with Argo CD, see RUNBOOK.md: scripts/install_argocd.sh.)
set -euo pipefail
cd "$(dirname "$0")/.."

if ! minikube status >/dev/null 2>&1; then
  echo ">> starting minikube"
  # Part 2 runs an LLM (~3 GiB): give minikube 4 CPUs and 8 GiB (Docker Desktop needs at least that much)
  minikube start --cpus=4 --memory=8192
fi

echo ">> building the image inside minikube (tag churn-api:local)"
minikube image build -t churn-api:local --build-opt=build-arg=GIT_SHA="$(git rev-parse HEAD 2>/dev/null || echo local)" .

echo ">> building the assistant image inside minikube (tag churn-agent:local)"
minikube image build -t churn-agent:local -f Dockerfile.agent .

echo ">> applying the manifests from k8s/"
kubectl apply -k k8s/
# Use the image built just now (the manifests in Git may point at GHCR).
kubectl -n churn set image deployment/churn-api api=churn-api:local
kubectl -n churn set image deployment/churn-agent agent=churn-agent:local
kubectl -n churn rollout status deployment/churn-api --timeout=180s
kubectl -n churn rollout status deployment/churn-agent --timeout=180s
echo ">> Ollama downloads the model the first time (~2 GB, a few minutes)"
kubectl -n churn rollout status deployment/ollama --timeout=900s

kubectl -n churn get pods -o wide
echo ">> done. Test it with: ./scripts/smoke_test.sh and ./scripts/smoke_test_agent.sh"
