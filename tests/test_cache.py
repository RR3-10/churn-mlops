"""Response cache (cost optimisation): a repeated question costs no LLM call."""

import pytest
from fastapi.testclient import TestClient

from src.agent import main
from src.agent.cache import ResponseCache
from src.agent.llm import LLMReply


class CountingLLM:
    model = "fake-llm"

    def __init__(self):
        self.calls = 0

    def chat(self, messages, tools=None):
        self.calls += 1
        return LLMReply("Low-risk customers get no offer.", prompt_tokens=300, completion_tokens=8)


def test_cache_is_off_by_default_and_expires():
    assert not ResponseCache(0).enabled
    c = ResponseCache(ttl_s=60)
    c.put("What do Low-risk  customers get?", {"answer": "x"})
    assert c.get("what do low-risk customers get?") == {"answer": "x"}  # case and spaces do not matter
    c.ttl_s = -1
    assert c.get("what do low-risk customers get?") is None


def test_cache_keeps_only_the_newest_items():
    c = ResponseCache(ttl_s=60, max_items=2)
    for q in ("a", "b", "c"):
        c.put(q, {"answer": q})
    assert c.get("a") is None and c.get("c") == {"answer": "c"}


@pytest.fixture()
def cached_client(monkeypatch):
    monkeypatch.setenv("CACHE_TTL_S", "600")
    with TestClient(main.app) as c:
        llm = CountingLLM()
        main.state["agent"].llm = llm
        yield c, llm


def test_second_identical_question_skips_the_llm(cached_client):
    client, llm = cached_client
    first = client.post("/chat", json={"message": "What do low-risk customers get?"}).json()
    second = client.post("/chat", json={"message": "What do low-risk customers get?"}).json()
    assert llm.calls == 1
    assert first["cached"] is False and second["cached"] is True
    assert second["answer"] == first["answer"]
    assert first["prompt_tokens"] == 300 and second["prompt_tokens"] == 0  # a hit costs no tokens


def test_blocked_questions_are_never_cached(cached_client):
    client, llm = cached_client
    for _ in range(2):
        assert client.post("/chat", json={"message": "a" * 5000}).json()["blocked"]  # over the input limit
    assert llm.calls == 0 and not main.state["cache"]._items
