#!/usr/bin/env bash
# Check that the deployed service answers /health and /predict.
#   ./scripts/smoke_test.sh            (uses a port-forward to the service)
set -euo pipefail
cd "$(dirname "$0")/.."
PORT="${PORT:-8000}"

kubectl -n churn port-forward svc/churn-api "${PORT}:80" >/dev/null 2>&1 &
PF=$!
trap 'kill $PF 2>/dev/null' EXIT
for i in $(seq 1 20); do curl -fs "localhost:${PORT}/health" >/dev/null 2>&1 && break; sleep 1; done

echo ">> GET /health"
curl -fsS "localhost:${PORT}/health"; echo
echo ">> POST /predict"
curl -fsS -X POST "localhost:${PORT}/predict" -H "Content-Type: application/json" -d @sample_request.json; echo
echo ">> smoke test passed"
