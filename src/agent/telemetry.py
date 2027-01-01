"""Telemetry for the churn assistant: OpenTelemetry traces and Prometheus metrics.

Traces  every /chat request is one trace: agent.chat -> retrieval.search -> llm.chat -> tool.predict_churn
        -> retrieval.policy -> llm.chat. Sent to Jaeger over OTLP when OTEL_EXPORTER_OTLP_ENDPOINT is
        set (k8s/agent-config.env); otherwise spans are still made (trace ids work) but not exported.
Metrics GET /metrics for Prometheus: the golden signals, tokens, tool calls, guardrail events and the
        inputs/outputs we watch for drift. The dashboard is k8s/monitoring/agent-dashboard.json.

Same functions as the first (no-op) version, so the agent code did not change."""

import os
import re
from contextlib import contextmanager

from fastapi import Response
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import Decision, ParentBased, Sampler, SamplingResult
from opentelemetry.trace import Status, StatusCode
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

# ---------- metrics ----------
SECONDS = (0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 20, 30, 45, 60, 120)
REQUESTS = Counter("agent_http_requests_total", "HTTP requests", ["path", "status"])
LATENCY = Histogram("agent_http_request_duration_seconds", "HTTP request latency", ["path"], buckets=SECONDS)
LLM_TOKENS = Counter("agent_llm_tokens_total", "LLM tokens", ["model", "kind"])  # kind = prompt | completion
LLM_CALLS = Counter("agent_llm_calls_total", "LLM calls", ["model"])
LLM_LATENCY = Histogram("agent_llm_call_duration_seconds", "One LLM call", ["model"], buckets=SECONDS)
TOOL_CALLS = Counter("agent_tool_calls_total", "Tool calls", ["tool", "outcome"])  # ok | rejected | error
TOOL_LATENCY = Histogram(
    "agent_tool_duration_seconds",
    "Tool call latency",
    ["tool"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 5),
)
GUARDRAIL = Counter("agent_guardrail_events_total", "Guardrail blocks and redactions", ["reason"])
CACHE = Counter("agent_cache_events_total", "Response cache lookups", ["result"])  # result = hit | miss
# drift: what users ask (length, language) and what the model predicts, compared with last week / training
QUESTION_CHARS = Histogram(
    "agent_question_chars", "Question length (characters)", buckets=(20, 50, 100, 200, 400, 800, 1500)
)
QUESTIONS = Counter("agent_questions_total", "Questions by language", ["lang"])
CHURN_PROB = Histogram(
    "agent_churn_probability",
    "churn_probability returned by the tool",
    buckets=(0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0),
)

_ARABIC = re.compile(r"[\u0600-\u06ff]")
_LATIN = re.compile(r"[A-Za-z]")


# ---------- tracing ----------
class _SkipProbes(Sampler):
    """FastAPI traces every request by itself; drop the probe and scrape requests (one every few
    seconds) so Jaeger only holds real questions."""

    SKIP = {"GET /metrics", "GET /health", "GET /ready"}

    def should_sample(self, parent_context, trace_id, name, kind=None, attributes=None, links=None, trace_state=None):
        if name in self.SKIP:
            return SamplingResult(Decision.DROP)
        return SamplingResult(Decision.RECORD_AND_SAMPLE, attributes)

    def get_description(self) -> str:
        return "SkipProbes"


_provider = TracerProvider(
    resource=Resource.create({"service.name": os.getenv("OTEL_SERVICE_NAME", "churn-agent")}),
    sampler=ParentBased(root=_SkipProbes()),
)
if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    # reads OTEL_EXPORTER_OTLP_ENDPOINT itself and sends to <endpoint>/v1/traces
    _provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
trace.set_tracer_provider(_provider)
tracer = trace.get_tracer("churn-agent")


class _Span:
    def __init__(self, otel_span):
        self._span = otel_span

    def set_attribute(self, key, value):
        self._span.set_attribute(key, value)

    def record_error(self, message: str):
        self._span.set_status(Status(StatusCode.ERROR, message))
        self._span.add_event("error", {"message": message})


@contextmanager
def span(name: str, **attributes):
    with tracer.start_as_current_span(name, attributes=attributes) as s:
        yield _Span(s)


def current_trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None


def setup(app) -> None:
    @app.get("/metrics", include_in_schema=False)
    def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def record_request(path: str, status: int, seconds: float) -> None:
    if path == "/metrics":
        return
    path = path if path in ("/chat", "/health", "/ready") else "other"  # bounded label values
    REQUESTS.labels(path, str(status)).inc()
    LATENCY.labels(path).observe(seconds)


def record_llm(model: str, prompt_tokens: int, completion_tokens: int, seconds: float) -> None:
    LLM_CALLS.labels(model).inc()
    LLM_TOKENS.labels(model, "prompt").inc(prompt_tokens)
    LLM_TOKENS.labels(model, "completion").inc(completion_tokens)
    LLM_LATENCY.labels(model).observe(seconds)


def record_tool(name: str, outcome: str, seconds: float, result: dict | None = None) -> None:
    TOOL_CALLS.labels(name, outcome).inc()
    TOOL_LATENCY.labels(name).observe(seconds)
    if outcome == "ok" and result and "churn_probability" in result:
        CHURN_PROB.observe(result["churn_probability"])


def record_guardrail(reason: str) -> None:
    GUARDRAIL.labels(reason).inc()


def record_cache(hit: bool) -> None:
    CACHE.labels("hit" if hit else "miss").inc()


def record_question(text: str) -> None:
    QUESTION_CHARS.observe(len(text))
    ar, la = len(_ARABIC.findall(text)), len(_LATIN.findall(text))
    QUESTIONS.labels("ar" if ar >= la else "en").inc()
