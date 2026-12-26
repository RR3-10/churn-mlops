"""Churn assistant API.

POST /chat    ask a question in English or Arabic; the agent may call the Part 1 /predict service
GET  /health  liveness: the process is up and the knowledge base is loaded
GET  /ready   readiness details: can we reach Ollama (and is the model pulled)?
"""

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from src.agent import guardrails, telemetry
from src.agent.agent import ChurnAgent
from src.agent.cache import ResponseCache
from src.agent.config import get_settings
from src.agent.llm import LLMError, OllamaClient
from src.agent.retriever import Retriever, load_chunks

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("churn-agent")
state: dict = {}


def build_agent() -> ChurnAgent:
    s = get_settings()
    llm = OllamaClient(s.ollama_url, s.model, s.llm_timeout_s, s.num_ctx)
    return ChurnAgent(s, llm, Retriever(load_chunks(s.knowledge_dir)))


@asynccontextmanager
async def lifespan(app: FastAPI):
    state["agent"] = build_agent()
    state["cache"] = ResponseCache(get_settings().cache_ttl_s)
    log.info("agent ready: model=%s chunks=%d", state["agent"].llm.model, len(state["agent"].retriever.chunks))
    yield
    state.clear()


app = FastAPI(title="Churn assistant (LLM agent)", version="2.0.0", lifespan=lifespan)
telemetry.setup(app)


class ChatRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "message": "Customer: 3 months, 89.5 JOD a month, 4 support calls, month-to-month, fiber. "
                "Will they churn and what should we offer?"
            }
        },
    )
    # a hard cap here; the guardrail enforces the real (lower) limit with a clear reason
    message: str = Field(min_length=1, max_length=8000)


class ChatResponse(BaseModel):
    answer: str
    blocked: bool = False
    reason: str | None = None
    tool_calls: list[dict] = []
    sources: list[str] = []
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached: bool = False
    trace_id: str | None = None


@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    telemetry.record_request(request.url.path, response.status_code, time.perf_counter() - start)
    return response


@app.get("/health")
def health():
    agent = state.get("agent")
    if agent is None:
        return JSONResponse(status_code=503, content={"status": "starting"})
    return {"status": "ok", "model": agent.llm.model, "knowledge_chunks": len(agent.retriever.chunks)}


@app.get("/ready")
def ready():
    agent = state["agent"]
    ok = agent.llm.ready()
    return JSONResponse(status_code=200 if ok else 503, content={"llm_ready": ok, "model": agent.llm.model})


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    agent: ChurnAgent = state["agent"]
    with telemetry.span("agent.chat") as s:
        trace_id = telemetry.current_trace_id()
        verdict = guardrails.check_input(req.message)
        s.set_attribute("guardrail.allowed", verdict.allowed)
        if verdict.redactions:
            s.set_attribute("guardrail.redactions", ", ".join(verdict.redactions))
        if not verdict.allowed:
            telemetry.record_guardrail(verdict.reason or "blocked")
            log.info("blocked request: %s", verdict.reason)
            return ChatResponse(
                answer="Sorry, I can't help with that request.",
                blocked=True,
                reason=verdict.reason,
                model=agent.llm.model,
                trace_id=trace_id,
            )
        for r in verdict.redactions:
            telemetry.record_guardrail(f"redacted_{r}")
        telemetry.record_question(verdict.text)
        cache: ResponseCache = state["cache"]
        hit = cache.get(verdict.text)
        if cache.enabled:
            telemetry.record_cache(hit is not None)
        if hit is not None:
            s.set_attribute("cache.hit", True)
            # a cached answer costs no LLM call: report 0 tokens, so token counts stay honest
            return ChatResponse(**{**hit, "prompt_tokens": 0, "completion_tokens": 0}, cached=True, trace_id=trace_id)
        try:
            result = agent.answer(verdict.text)
        except LLMError as exc:
            s.record_error(str(exc))
            log.error("LLM failure: %s", exc)
            return JSONResponse(
                status_code=503,
                content={"detail": "The language model is unavailable. Try again shortly.", "trace_id": trace_id},
            )
        response = ChatResponse(
            answer=guardrails.check_output(result.answer),
            tool_calls=result.tool_calls,
            sources=result.sources,
            model=agent.llm.model,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            trace_id=trace_id,
        )
        predict_down = any(
            str(c["result"].get("error", "")).startswith("prediction service") for c in result.tool_calls
        )
        if not predict_down:  # an answer given while /predict was down must not be repeated after the fix
            cache.put(verdict.text, response.model_dump(exclude={"trace_id", "cached"}))
        return response
