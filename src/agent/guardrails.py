"""Guardrails interface used by the agent.

check_input runs before anything reaches the LLM; check_output runs on every answer.
This first version only enforces the input limits. Part B (evaluation and guardrails) replaces
this file with the full checks (PII redaction, prompt-injection blocking), keeping the same functions."""

import os
from dataclasses import dataclass, field

MAX_INPUT_CHARS = int(os.getenv("MAX_INPUT_CHARS", "1500"))


@dataclass
class Verdict:
    allowed: bool
    text: str
    reason: str | None = None
    redactions: list[str] = field(default_factory=list)


def check_input(text: str) -> Verdict:
    text = (text or "").strip()
    if not text:
        return Verdict(False, text, "empty")
    if len(text) > MAX_INPUT_CHARS:
        return Verdict(False, text[:MAX_INPUT_CHARS], "too_long")
    return Verdict(True, text)


def check_output(text: str) -> str:
    return text
