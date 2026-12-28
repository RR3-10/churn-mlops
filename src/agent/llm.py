"""A small client for Ollama's /api/chat. It returns the answer, any tool calls the model asked
for, and the token counts Ollama reports (used for metrics and cost)."""

import json
import time
from dataclasses import dataclass, field

import httpx


class LLMError(RuntimeError):
    """Ollama could not be reached or returned an error."""


@dataclass
class ToolCall:
    name: str
    arguments: dict


@dataclass
class LLMReply:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0


def _parse_tool_calls(message: dict) -> list[ToolCall]:
    calls = []
    for call in message.get("tool_calls") or []:
        fn = call.get("function", {})
        args = fn.get("arguments") or {}
        if isinstance(args, str):  # some models send the arguments as a JSON string
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}
        calls.append(ToolCall(name=fn.get("name", ""), arguments=args))
    return calls


class OllamaClient:
    def __init__(self, base_url: str, model: str, timeout_s: float = 120, num_ctx: int = 4096):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_s = timeout_s
        self.num_ctx = num_ctx

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> LLMReply:
        body = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": "30m",  # keep the model in memory: loading it again costs seconds
            # temperature 0 and a fixed seed: the same question gives the same answer,
            # so the golden-set evaluation in CI is repeatable
            "options": {"temperature": 0, "seed": 42, "num_ctx": self.num_ctx},
        }
        if tools:
            body["tools"] = tools
        start = time.perf_counter()
        try:
            r = httpx.post(f"{self.base_url}/api/chat", json=body, timeout=self.timeout_s)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(f"Ollama call failed: {exc}") from exc
        data = r.json()
        message = data.get("message", {})
        return LLMReply(
            content=(message.get("content") or "").strip(),
            tool_calls=_parse_tool_calls(message),
            prompt_tokens=int(data.get("prompt_eval_count") or 0),
            completion_tokens=int(data.get("eval_count") or 0),
            seconds=time.perf_counter() - start,
        )

    def ready(self) -> bool:
        """True when Ollama answers and the model has been pulled."""
        try:
            r = httpx.get(f"{self.base_url}/api/tags", timeout=3)
            names = {m.get("name") for m in r.json().get("models", [])}
        except (httpx.HTTPError, ValueError):
            return False
        return self.model in names or f"{self.model}:latest" in names
