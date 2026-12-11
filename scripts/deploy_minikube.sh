#!/usr/bin/env bash
# Deploy the API to minikube from this checkout, with no registry needed.
#   ./scripts/deploy_minikube.sh
# (For the GitOps way with Argo CD, see RUNBOOK.md: scripts/install_argocd.sh.)
set -euo pipefail
cd "$(dirname "$0")/.."

if ! minikube status >/dev/null 2>&1; then
  echo ">> starting minikube"
  minikube start --cpus=2 --memory=4096
fi

echo ">> building the image inside minikube (tag churn-api:local)"
minikube image build -t churn-api:local --build-opt=build-arg=GIT_SHA="$(git rev-parse HEAD 2>/dev/null || echo local)" .

echo ">> applying the manifests from k8s/"
kubectl apply -k k8s/
# Use the image built just now (the manifests in Git may point at GHCR).
kubectl -n churn set image deployment/churn-api api=churn-api:local
kubectl -n churn rollout status deployment/churn-api --timeout=180s

kubectl -n churn get pods -o wide
echo ">> done. Test it with: ./scripts/smoke_test.sh"
