#!/usr/bin/env bash
# Break the system on purpose for the live demo, find the cause in Jaeger and Grafana, then let Argo CD fix it.
#   ./scripts/fault_demo.sh llm-down   # Ollama gone  -> /chat 503, SLO alert, red llm.chat span
#   ./scripts/fault_demo.sh api-down   # churn-api gone -> red tool.predict_churn span, tool errors on the dashboard
#   ./scripts/fault_demo.sh traffic    # send questions so the dashboard and traces have data
#   ./scripts/fault_demo.sh restore    # turn Argo CD auto-sync back on: self-heal puts everything back from Git
# Argo CD self-heal would undo a manual change within seconds, so the fault first pauses auto-sync.
set -euo pipefail
cd "$(dirname "$0")/.."
URL="http://$(minikube ip):30081"

pause_argo() {
  kubectl -n argocd patch application churn-api --type merge -p '{"spec":{"syncPolicy":null}}' >/dev/null
  echo ">> Argo CD auto-sync paused (so the fault stays)"
}

ask() {
  curl -s -X POST "$URL/chat" -H "Content-Type: application/json" -d "{\"message\": \"$1\"}" \
    -w "   [HTTP %{http_code}, %{time_total}s]\n"
  echo
}

case "${1:-}" in
  llm-down)
    pause_argo
    kubectl -n churn scale deployment/ollama --replicas=0
    echo ">> Ollama is down. Ask a question:"
    ask "What discount do high-risk customers get?"
    echo ">> Now: Grafana 'Errors' panel goes red, alert ChurnAgentErrorBudgetFastBurn fires in ~2 min."
    echo ">> Jaeger (service churn-agent): the agent.chat span is red, error 'Ollama call failed'."
    ;;
  api-down)
    pause_argo
    kubectl -n churn scale deployment/churn-api --replicas=0
    echo ">> churn-api (Part 1) is down. Ask for a prediction:"
    ask "Customer: 3 months, 89.5 JOD a month, 4 support calls, month-to-month, fiber. Will they churn?"
    echo ">> Now: Jaeger shows a red tool.predict_churn span (ConnectError); the dashboard shows tool errors."
    ;;
  traffic)
    python3 scripts/load_test.py --url "$URL" --requests "${2:-20}" --concurrency 2
    ;;
  restore)
    kubectl apply -f k8s/argocd/application.yaml
    echo ">> Argo CD auto-sync and self-heal are back on: it restores the replicas from Git."
    kubectl -n churn rollout status deployment/ollama --timeout=300s
    kubectl -n churn rollout status deployment/churn-api --timeout=120s
    ask "What discount do high-risk customers get?"
    ;;
  *)
    echo "usage: $0 llm-down | api-down | traffic [n] | restore"; exit 1 ;;
esac
