#!/usr/bin/env bash
# Install Prometheus + Grafana (kube-prometheus-stack, pinned) and let Argo CD sync our monitoring.
#   ./scripts/install_monitoring.sh
# Grafana:  minikube service -n monitoring monitoring-grafana   (user admin, password in monitoring/values.yaml)
# Jaeger:   minikube service -n churn jaeger                     (the "ui" port)
set -euo pipefail
cd "$(dirname "$0")/.."

helm upgrade --install monitoring oci://ghcr.io/prometheus-community/charts/kube-prometheus-stack \
  --version 96.10.0 --namespace monitoring --create-namespace -f monitoring/values.yaml --wait --timeout 10m

kubectl apply -f k8s/argocd/monitoring.yaml
echo ">> waiting for Argo CD to sync churn-monitoring"
for i in $(seq 1 60); do
  s=$(kubectl -n argocd get application churn-monitoring -o jsonpath='{.status.sync.status}' 2>/dev/null || true)
  [ "$s" = "Synced" ] && break; sleep 5
done
kubectl -n churn get servicemonitor,prometheusrule,configmap -l 'grafana_dashboard' 2>/dev/null || true
kubectl -n churn get servicemonitor,prometheusrule
echo ">> Grafana: minikube service -n monitoring monitoring-grafana  (dashboard: 'Churn assistant')"
