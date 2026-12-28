#!/usr/bin/env bash
# Reliability test: kill a pod while sending requests, and show that
# (1) the service keeps answering and (2) Kubernetes replaces the pod by itself.
#   ./scripts/chaos_test.sh
set -euo pipefail
cd "$(dirname "$0")/.."
NS=churn
PORT="${PORT:-8001}"

kubectl -n $NS port-forward svc/churn-api "${PORT}:80" >/dev/null 2>&1 &
PF=$!
trap 'kill $PF 2>/dev/null' EXIT
for i in $(seq 1 20); do curl -fs "localhost:${PORT}/health" >/dev/null 2>&1 && break; sleep 1; done

echo ">> pods before:"
kubectl -n $NS get pods -l app=churn-api
VICTIM=$(kubectl -n $NS get pods -l app=churn-api -o jsonpath='{.items[0].metadata.name}')
echo ">> deleting pod $VICTIM"
START=$(date +%s)
kubectl -n $NS delete pod "$VICTIM" --wait=false

ok=0; fail=0
for i in $(seq 1 20); do
  if curl -fs -m 2 "localhost:${PORT}/health" >/dev/null; then ok=$((ok+1)); else fail=$((fail+1)); fi
  sleep 0.5
done
echo ">> requests during the failure: ${ok} ok, ${fail} failed"

kubectl -n $NS wait --for=condition=available deployment/churn-api --timeout=120s >/dev/null
until [ "$(kubectl -n $NS get deploy churn-api -o jsonpath='{.status.readyReplicas}')" = "2" ]; do sleep 1; done
echo ">> back to 2 ready pods after $(( $(date +%s) - START ))s"
kubectl -n $NS get pods -l app=churn-api
