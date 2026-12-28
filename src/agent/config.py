"""All settings come from environment variables (set in k8s/agent.yaml), so the same image runs
locally, in CI and in minikube. They are read when Settings() is created, not at import time."""

import os
from dataclasses import dataclass, field


def _env(name: str, default: str):
    return field(default_factory=lambda: os.getenv(name, default))


@dataclass(frozen=True)
class Settings:
    ollama_url: str = _env("OLLAMA_URL", "http://localhost:11434")
    model: str = _env("LLM_MODEL", "qwen2.5:3b")
    churn_api_url: str = _env("CHURN_API_URL", "http://localhost:8000")
    rag_top_k: int = field(default_factory=lambda: int(os.getenv("RAG_TOP_K", "3")))
    max_steps: int = field(default_factory=lambda: int(os.getenv("AGENT_MAX_STEPS", "3")))
    num_ctx: int = field(default_factory=lambda: int(os.getenv("LLM_NUM_CTX", "4096")))
    llm_timeout_s: float = field(default_factory=lambda: float(os.getenv("LLM_TIMEOUT_S", "120")))
    tool_timeout_s: float = field(default_factory=lambda: float(os.getenv("TOOL_TIMEOUT_S", "5")))
    knowledge_dir: str = _env("KNOWLEDGE_DIR", "knowledge")
    cache_ttl_s: float = field(default_factory=lambda: float(os.getenv("CACHE_TTL_S", "0")))


def get_settings() -> Settings:
    return Settings()
