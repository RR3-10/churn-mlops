#!/usr/bin/env bash
# Install Argo CD in minikube and let it deploy k8s/ from the GitHub repository (GitOps).
#   ./scripts/install_argocd.sh https://github.com/OWNER/REPO.git
set -euo pipefail
cd "$(dirname "$0")/.."
REPO_URL="${1:?usage: $0 https://github.com/OWNER/REPO.git}"

kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -n argocd --server-side --force-conflicts \
  -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml
echo ">> waiting for Argo CD to start (can take 2-3 minutes)"
kubectl -n argocd rollout status deployment/argocd-server --timeout=300s
kubectl -n argocd rollout status deployment/argocd-repo-server --timeout=300s

sed "s|https://github.com/OWNER/REPO.git|${REPO_URL}|" k8s/argocd/application.yaml | kubectl apply -f -

echo ">> Argo CD is watching ${REPO_URL} (path k8s/, branch main)"
echo ">> UI:  kubectl -n argocd port-forward svc/argocd-server 8080:443   then https://localhost:8080"
echo -n ">> user: admin   password: "
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d; echo
