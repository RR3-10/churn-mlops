"""Builds k8s/monitoring/agent-dashboard.json (the Grafana dashboard of the churn assistant).
Edit the panels here and run:  python monitoring/build_dashboard.py"""

import json
from pathlib import Path

DS = {"type": "prometheus", "uid": "prometheus"}
CHAT = 'path="/chat"'
panels, y = [], 0


def row(title):
    global y
    panels.append({"type": "row", "title": title, "collapsed": False, "gridPos": {"h": 1, "w": 24, "x": 0, "y": y}})
    y += 1


def panel(title, targets, unit="short", kind="timeseries", w=6, h=8, x=0, desc="", thresholds=None, extra=None):
    p = {
        "type": kind,
        "title": title,
        "description": desc,
        "datasource": DS,
        "gridPos": {"h": h, "w": w, "x": x, "y": y},
        "targets": [
            {"refId": chr(65 + i), "datasource": DS, "expr": e, "legendFormat": lg} for i, (e, lg) in enumerate(targets)
        ],
        "fieldConfig": {"defaults": {"unit": unit}, "overrides": []},
        "options": {},
    }
    if thresholds:
        p["fieldConfig"]["defaults"]["thresholds"] = {"mode": "absolute", "steps": thresholds}
        if kind == "timeseries":
            p["fieldConfig"]["defaults"]["custom"] = {"thresholdsStyle": {"mode": "line"}}
    if extra:
        p.update(extra)
    panels.append(p)


def next_row(h=8):
    global y
    y += h


err_ratio = (
    f'(sum(rate(agent_http_requests_total{{{CHAT},status=~"5.."}}[5m])) or vector(0))'
    f" / sum(rate(agent_http_requests_total{{{CHAT}}}[5m]))"
)
avail_1h = (
    f'1 - ((sum(rate(agent_http_requests_total{{{CHAT},status=~"5.."}}[1h])) or vector(0))'
    f" / sum(rate(agent_http_requests_total{{{CHAT}}}[1h])))"
)

row("Golden signals: traffic, errors, latency, saturation")
panel(
    "Traffic: /chat requests per second",
    [(f"sum by (status) (rate(agent_http_requests_total{{{CHAT}}}[1m]))", "{{status}}")],
    "reqps",
    x=0,
)
panel(
    "Errors: share of /chat that failed (5xx)",
    [(err_ratio, "error ratio")],
    "percentunit",
    x=6,
    desc="SLO: 99% succeed, so the red line is the 1% error budget.",
    thresholds=[{"color": "green", "value": None}, {"color": "red", "value": 0.01}],
)
panel(
    "Latency: /chat p50 and p95",
    [
        (
            f"histogram_quantile(0.50, sum by (le) (rate(agent_http_request_duration_seconds_bucket{{{CHAT}}}[5m])))",
            "p50",
        ),
        (
            f"histogram_quantile(0.95, sum by (le) (rate(agent_http_request_duration_seconds_bucket{{{CHAT}}}[5m])))",
            "p95",
        ),
    ],
    "s",
    x=12,
    thresholds=[{"color": "green", "value": None}, {"color": "red", "value": 30}],
)
panel(
    "Saturation: Ollama CPU (cores) and memory",
    [
        ('sum(rate(container_cpu_usage_seconds_total{namespace="churn",container="ollama"}[1m]))', "CPU cores"),
        ('sum(container_memory_working_set_bytes{namespace="churn",container="ollama"}) / 2^30', "memory GiB"),
    ],
    "short",
    x=18,
    desc="The LLM is CPU-bound: when CPU is at its limit (4 cores), latency grows.",
)
next_row()

row("LLM: tokens, model calls, tool calls, guardrails")
panel(
    "Tokens per second (prompt vs completion)",
    [("sum by (kind) (rate(agent_llm_tokens_total[1m]))", "{{kind}}")],
    "short",
    x=0,
    desc="Tokens are the unit of LLM cost (COST.md).",
)
panel(
    "Tokens per answered request",
    [
        (
            f'sum(rate(agent_llm_tokens_total[5m])) / sum(rate(agent_http_requests_total{{{CHAT},status="200"}}[5m]))',
            "tokens / request",
        )
    ],
    "short",
    x=6,
)
panel(
    "LLM call latency p95 and calls per second",
    [
        (
            "histogram_quantile(0.95, sum by (le) (rate(agent_llm_call_duration_seconds_bucket[5m])))",
            "LLM call p95 (s)",
        ),
        ("sum(rate(agent_llm_calls_total[1m]))", "LLM calls/s"),
    ],
    "short",
    x=12,
)
panel(
    "predict_churn tool calls by outcome",
    [("sum by (outcome) (rate(agent_tool_calls_total[5m]))", "{{outcome}}")],
    "reqps",
    x=18,
    desc="ok = a prediction; rejected = invented or missing data refused (by design); error = churn-api down.",
)
next_row()
panel(
    "Guardrail events in the last hour",
    [("sum by (reason) (increase(agent_guardrail_events_total[1h]))", "{{reason}}")],
    "short",
    kind="bargauge",
    w=8,
    x=0,
    desc="prompt_injection and too_long are blocked; redacted_* means personal data was removed.",
)
panel(
    "Response cache hit rate (cost optimisation)",
    [('sum(rate(agent_cache_events_total{result="hit"}[5m])) / sum(rate(agent_cache_events_total[5m]))', "hit rate")],
    "percentunit",
    w=8,
    x=8,
    desc="A hit costs no LLM call (COST.md). Each pod has its own cache.",
)
panel(
    "SLO: availability over the last hour",
    [(avail_1h, "availability")],
    "percentunit",
    kind="stat",
    w=4,
    x=16,
    thresholds=[{"color": "red", "value": None}, {"color": "green", "value": 0.99}],
)
panel(
    "SLO: error-budget burn rate (1h)",
    [
        (
            f"(1 - ({avail_1h})) / 0.01",
            "burn rate",
        )
    ],
    "short",
    kind="stat",
    w=4,
    x=20,
    desc="1 = spending the budget exactly; 14.4 or more pages someone (ChurnAgentErrorBudgetFastBurn).",
    thresholds=[{"color": "green", "value": None}, {"color": "orange", "value": 1}, {"color": "red", "value": 14.4}],
)
next_row()

row("Drift: are the questions and the predictions changing?")
q_len = "sum(rate(agent_question_chars_sum[1h])) / sum(rate(agent_question_chars_count[1h]))"
ar = 'sum(rate(agent_questions_total{lang="ar"}[1h])) / sum(rate(agent_questions_total[1h]))'
prob = "sum(rate(agent_churn_probability_sum[1h])) / sum(rate(agent_churn_probability_count[1h]))"
panel(
    "Input drift: average question length",
    [(q_len, "last hour"), (q_len.replace("[1h])", "[1h] offset 1d)"), "same hour yesterday")],
    "short",
    w=8,
    x=0,
)
panel(
    "Input drift: share of questions in Arabic",
    [(ar, "last hour"), (ar.replace("[1h])", "[1h] offset 1d)"), "same hour yesterday")],
    "percentunit",
    w=8,
    x=8,
)
panel(
    "Prediction drift: mean churn probability vs training",
    [(prob, "live (last hour)"), ("vector(0.413)", "training data (churn_v1)")],
    "percentunit",
    w=8,
    x=16,
    desc="0.413 = mean probability of the champion on churn_v1.csv. A large gap means the customers changed.",
)
next_row()
panel(
    "Churn probability distribution (tool results, last hour)",
    [("sum by (le) (increase(agent_churn_probability_bucket[1h]))", "{{le}}")],
    "short",
    kind="bargauge",
    w=24,
    h=7,
    x=0,
    extra={
        "targets": [
            {
                "refId": "A",
                "datasource": DS,
                "expr": "sum by (le) (increase(agent_churn_probability_bucket[1h]))",
                "legendFormat": "{{le}}",
                "format": "heatmap",
            }
        ]
    },
)

for i, p in enumerate(panels, start=1):
    p["id"] = i

dashboard = {
    "title": "Churn assistant (Project Part 2)",
    "uid": "churn-agent",
    "schemaVersion": 39,
    "version": 1,
    "editable": True,
    "refresh": "10s",
    "time": {"from": "now-1h", "to": "now"},
    "timezone": "browser",
    "tags": ["ai381", "project2", "llm"],
    "panels": panels,
}
out = Path(__file__).resolve().parents[1] / "k8s" / "monitoring" / "agent-dashboard.json"
out.write_text(json.dumps(dashboard, indent=2) + "\n")
print(f"wrote {out} ({len(panels)} panels)")
