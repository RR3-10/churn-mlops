"""Telemetry interface used by the agent: spans (tracing) and metrics.

The agent code calls these functions around every LLM call, retrieval and tool call. This first
version records nothing (no-op). Part C (observability) replaces this file with OpenTelemetry
tracing and Prometheus metrics, keeping the same functions, so the agent code does not change."""

from contextlib import contextmanager


class _Span:
    def set_attribute(self, key, value):
        pass

    def record_error(self, message: str):
        pass


@contextmanager
def span(name: str, **attributes):
    yield _Span()


def setup(app) -> None:
    pass


def current_trace_id() -> str | None:
    return None


def record_request(path: str, status: int, seconds: float) -> None:
    pass


def record_llm(model: str, prompt_tokens: int, completion_tokens: int, seconds: float) -> None:
    pass


def record_tool(name: str, outcome: str, seconds: float, result: dict | None = None) -> None:
    pass


def record_guardrail(reason: str) -> None:
    pass


def record_cache(hit: bool) -> None:
    pass


def record_question(text: str) -> None:
    pass
