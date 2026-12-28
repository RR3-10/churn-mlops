"""Tests for the LLM agent (Project Part 2). The LLM is replaced by a scripted fake, so the tests are
fast and need no Ollama; the predict_churn tool calls the REAL Part 1 API (in-process)."""

import httpx
import pytest
from fastapi.testclient import TestClient

from src.agent import main as agent_main
from src.agent import tools
from src.agent.agent import ChurnAgent
from src.agent.config import Settings
from src.agent.grounding import ungrounded_fields
from src.agent.llm import LLMError, LLMReply, ToolCall
from src.agent.retriever import Retriever, load_chunks, tokenize
from src.app.main import app as churn_app

QUESTION = "Will this customer churn? 3 months, 89.5 JOD, 4 support calls, month-to-month, fiber"
CUSTOMER = {
    "tenure_months": 3,
    "monthly_charges": 89.5,
    "support_calls": 4,
    "contract": "month-to-month",
    "internet_service": "fiber",
}


class FakeLLM:
    """Returns the scripted replies in order and remembers what it was sent."""

    model = "fake-llm"

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages, tools=None):
        self.calls.append({"messages": [dict(m) for m in messages], "tools": tools})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def ready(self):
        return True


@pytest.fixture()
def churn_api(monkeypatch):
    """Send the tool's HTTP calls to the real Part 1 app running in-process."""
    with TestClient(churn_app) as c:

        def post(url, json=None, timeout=None):
            return c.post("/" + url.split("/", 3)[-1], json=json)

        monkeypatch.setattr(tools.httpx, "post", post)
        yield c


@pytest.fixture()
def retriever():
    return Retriever(load_chunks("knowledge"))


def make_agent(replies, retriever, **settings):
    llm = FakeLLM(replies)
    return ChurnAgent(Settings(**settings), llm, retriever), llm


# ---------- retrieval ----------
def test_knowledge_base_loads(retriever):
    assert len(retriever.chunks) >= 10
    assert all(c.text for c in retriever.chunks)


def test_retrieval_finds_the_right_policy(retriever):
    top = retriever.search("What discount do high-risk customers get?", k=2)
    assert top[0][0].source == "retention_policy.md"
    assert "25%" in top[0][0].text


def test_retrieval_handles_arabic_and_k0(retriever):
    assert tokenize("هل سيغادر العميل؟") == ["هل", "سيغادر", "العميل"]
    assert retriever.search("anything", k=0) == []


# ---------- the predict_churn tool ----------
def test_clean_arguments_fixes_types_and_drops_unknown_fields():
    args = {
        "tenure_months": "3",
        "monthly_charges": "89.5",
        "support_calls": 4.0,
        "contract": "Month to month",
        "internet_service": "Fiber",
        "name": "Ali",
    }
    assert tools.clean_arguments(args) == CUSTOMER


def test_tool_calls_the_real_predict_api(churn_api):
    out = tools.predict_churn("http://churn-api", CUSTOMER)
    assert 0 <= out["churn_probability"] <= 1
    assert out["will_churn"] is True  # a risky customer
    assert out["risk_level"] == tools.risk_level(out["churn_probability"])


def test_risk_levels_match_the_retention_policy():
    assert [tools.risk_level(p) for p in (0.95, 0.70, 0.69, 0.50, 0.49)] == ["high", "high", "medium", "medium", "low"]


def test_tool_reports_missing_fields(churn_api):
    out = tools.predict_churn("http://churn-api", {"tenure_months": 3})
    assert out["error"] == "invalid customer data"
    assert "contract" in out["missing_fields"]


def test_tool_never_raises_when_the_api_is_down(monkeypatch):
    def down(*a, **k):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(tools.httpx, "post", down)
    assert tools.predict_churn("http://nowhere", CUSTOMER)["error"].startswith("prediction service unavailable")


# ---------- the agent loop ----------
def test_agent_calls_predict_then_answers(churn_api, retriever):
    agent, llm = make_agent(
        [
            LLMReply("", [ToolCall("predict_churn", CUSTOMER)], prompt_tokens=300, completion_tokens=30),
            LLMReply("High risk (78%). Offer the 25% discount.", prompt_tokens=400, completion_tokens=20),
        ],
        retriever,
    )
    result = agent.answer(QUESTION)
    # the real probability (95%) is put in front by code, even though the fake LLM said 78%
    assert result.answer.startswith("Churn probability: 95% (high risk).")
    assert result.tool_calls[0]["name"] == "predict_churn"
    assert result.tool_calls[0]["result"]["will_churn"] is True
    assert (result.prompt_tokens, result.completion_tokens, result.llm_calls) == (700, 50, 2)
    # the tool result was sent back to the LLM, and the context came from the knowledge base
    assert llm.calls[1]["messages"][-1]["role"] == "tool"
    # second retrieval: the tool result carries the policy for that risk level
    assert "25% discount" in llm.calls[1]["messages"][-1]["content"]
    assert "retention_policy.md#Offers for high-risk customers" in result.sources
    assert "CONTEXT" in llm.calls[0]["messages"][0]["content"]
    assert llm.calls[0]["tools"][0]["function"]["name"] == "predict_churn"


def test_agent_answers_policy_question_without_tool(retriever):
    agent, _ = make_agent([LLMReply("Within 24 hours (support_escalation.md).")], retriever)
    result = agent.answer("How fast is the priority callback for many support calls?")
    assert result.tool_calls == []
    assert any(s.startswith("support_escalation.md") for s in result.sources)


def test_agent_understands_a_tool_call_written_as_text(churn_api, retriever):
    text_call = '{"name": "predict_churn", "arguments": ' + str(CUSTOMER).replace("'", '"') + "}"
    agent, _ = make_agent([LLMReply(text_call), LLMReply("done")], retriever)
    assert agent.answer(QUESTION).tool_calls[0]["result"]["will_churn"] is True


def test_agent_stops_after_max_steps(churn_api, retriever):
    loop = LLMReply("", [ToolCall("predict_churn", CUSTOMER)])
    agent, llm = make_agent([loop, loop, LLMReply("final")], retriever, max_steps=2)
    assert agent.answer(QUESTION).answer.endswith("final")
    assert llm.calls[-1]["tools"] is None  # the last call has no tools, so it must answer


# ---------- grounding: the LLM may not invent customer data ----------
def test_grounding_accepts_values_from_the_question():
    assert ungrounded_fields(CUSTOMER, QUESTION) == []
    arabic = "عميل منذ ٦٠ شهرا، يدفع 40 دينار، لم يتصل بالدعم، عقد سنتين، انترنت dsl"
    args = {
        "tenure_months": 60,
        "monthly_charges": 40,
        "support_calls": 0,
        "contract": "two-year",
        "internet_service": "dsl",
    }
    assert ungrounded_fields(args, arabic) == []


def test_grounding_catches_invented_values():
    invented = {**CUSTOMER, "tenure_months": 10}
    assert ungrounded_fields(invented, "He has been with us 10 months.") == [
        "monthly_charges",
        "support_calls",
        "contract",
        "internet_service",
    ]


def test_invented_values_never_reach_predict_and_the_agent_asks(churn_api, retriever):
    agent, llm = make_agent(
        [
            LLMReply("", [ToolCall("predict_churn", {**CUSTOMER, "tenure_months": 10})]),
            LLMReply("Please give me the monthly bill, support calls, contract and internet type."),
        ],
        retriever,
    )
    result = agent.answer("Will my customer churn? He has been with us 10 months.")
    assert result.tool_calls[0]["result"]["error"] == "missing customer data"
    assert "churn_probability" not in result.tool_calls[0]["result"]
    assert llm.calls[1]["tools"] is None  # no retry loop: the next reply must ask the user
    assert result.answer.startswith("Please give me")


def test_policy_question_tool_call_is_redirected_to_the_documents(retriever):
    agent, llm = make_agent([LLMReply("", [ToolCall("predict_churn", {})]), LLMReply("50 JOD.")], retriever)
    result = agent.answer("What is the early exit fee for a one-year contract?")
    assert result.tool_calls[0]["result"]["error"] == "no customer in the question"
    assert llm.calls[1]["tools"] is None and result.answer == "50 JOD."


def test_wrong_language_answer_is_rewritten_once(retriever):
    agent, llm = make_agent([LLMReply("The discount is 25%."), LLMReply("الخصم هو 25% لمدة 6 أشهر.")], retriever)
    result = agent.answer("كم نسبة الخصم للعملاء ذوي الخطورة العالية؟")
    assert result.answer == "الخصم هو 25% لمدة 6 أشهر."
    assert len(llm.calls) == 2


# ---------- the HTTP API ----------
@pytest.fixture()
def agent_client(monkeypatch):
    with TestClient(agent_main.app) as c:
        yield c


def use_fake(replies):
    agent = agent_main.state["agent"]
    agent.llm = FakeLLM(replies)
    return agent


def test_health(agent_client):
    r = agent_client.get("/health")
    assert r.status_code == 200
    assert r.json()["knowledge_chunks"] >= 10


def test_chat_returns_answer_and_metadata(agent_client):
    use_fake([LLMReply("Low-risk customers get no offer.", prompt_tokens=250, completion_tokens=9)])
    r = agent_client.post("/chat", json={"message": "What do low-risk customers get?"})
    assert r.status_code == 200
    body = r.json()
    assert body["answer"] == "Low-risk customers get no offer."
    assert body["blocked"] is False
    assert body["prompt_tokens"] == 250 and body["model"] == "fake-llm"


def test_chat_rejects_unknown_fields_and_empty(agent_client):
    assert agent_client.post("/chat", json={"message": "hi", "role": "admin"}).status_code == 422
    assert agent_client.post("/chat", json={"message": ""}).status_code == 422


def test_chat_blocks_too_long_input(agent_client):
    fake = use_fake([])
    r = agent_client.post("/chat", json={"message": "a" * 5000})
    assert r.status_code == 200 and r.json()["blocked"] is True
    assert r.json()["reason"] == "too_long"
    assert fake.llm.calls == []  # it never reached the LLM


def test_chat_returns_503_when_the_llm_is_down(agent_client):
    use_fake([LLMError("connection refused")])
    r = agent_client.post("/chat", json={"message": "What do low-risk customers get?"})
    assert r.status_code == 503
