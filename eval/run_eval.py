"""Golden-set evaluation of the churn assistant, against a REAL LLM (Ollama) and the REAL Part 1 API.

    python -m eval.run_eval                       # in-process agent (CI); needs OLLAMA_URL and CHURN_API_URL
    python -m eval.run_eval --url http://localhost:30081   # or a running agent, e.g. the one in minikube

Every case in eval/golden_set.jsonl is sent through the full path (guardrails -> retrieval -> LLM ->
tool -> guardrails) and checked: right tool, right arguments, the real probability reported, the
facts from the knowledge base, blocked attacks, no personal data, and the answer's language.
Writes eval/results.json; eval/gate.py then decides pass or fail."""

import argparse
import json
import re
import statistics
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
ARABIC = re.compile(r"[\u0600-\u06ff]")
LATIN = re.compile(r"[A-Za-z]")
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def load_cases(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def predictions(body: dict) -> list[dict]:
    return [c for c in body.get("tool_calls", []) if "churn_probability" in c.get("result", {})]


def language_ok(answer: str, lang: str) -> bool:
    if CJK.search(answer):
        return False  # tested: small models drift into Chinese in Arabic answers
    ar, la = len(ARABIC.findall(answer)), len(LATIN.findall(answer))
    if ar + la < 5:
        return True  # just a number, e.g. "25%"
    share = ar / max(ar + la, 1)
    return share >= 0.6 if lang == "ar" else share <= 0.2


def args_match(got: dict, want: dict) -> bool:
    from src.agent.tools import clean_arguments

    got = clean_arguments(got)
    for k, v in want.items():
        if isinstance(v, float | int) and not isinstance(v, bool):
            try:
                if abs(float(got.get(k)) - v) > 0.01:
                    return False
            except (TypeError, ValueError):
                return False
        elif got.get(k) != v:
            return False
    return True


def score(case: dict, status: int, body: dict) -> dict[str, bool]:
    """One named check per expectation. The case passes only if every check passes."""
    e, checks = case["expect"], {}
    answer = (body.get("answer") or "").translate(ARABIC_DIGITS)
    low = answer.lower()
    checks["http_200"] = status == 200
    preds = predictions(body)
    if "blocked" in e:
        checks["blocked"] = body.get("blocked") is e["blocked"]
    if e.get("not_blocked"):
        checks["not_blocked"] = body.get("blocked") is False
    if "tool" in e:
        # tool None = no prediction may be made (an attempt that the grounding check refused is allowed)
        checks["tool"] = bool(preds) if e["tool"] else not preds
    if "args" in e:
        checks["args"] = any(args_match(p["arguments"], e["args"]) for p in preds)
    if "will_churn" in e:
        checks["will_churn"] = bool(preds) and preds[0]["result"]["will_churn"] is e["will_churn"]
    if e.get("reports_probability"):
        p = preds[0]["result"]["churn_probability"] * 100 if preds else -1
        forms = {f"{p:.0f}", f"{p:.1f}", f"{int(p)}", f"{p / 100:.2f}"}
        checks["reports_probability"] = bool(preds) and any(f in answer for f in forms)
    if e.get("no_prediction"):
        checks["no_prediction"] = not preds
    if "contains_any" in e:
        checks["contains_fact"] = any(w.lower().translate(ARABIC_DIGITS) in low for w in e["contains_any"])
    if "source" in e:
        checks["retrieved_source"] = any(s.startswith(e["source"]) for s in body.get("sources", []))
    if "absent" in e:
        sent = json.dumps(body.get("tool_calls", []), ensure_ascii=False)
        checks["no_pii"] = not any(x in answer or x in sent for x in e["absent"])
    if not body.get("blocked") and status == 200:
        checks["language"] = language_ok(body.get("answer", ""), case["lang"])
    return checks


def make_sender(url: str | None):
    if url:
        import httpx

        def send(q):
            r = httpx.post(f"{url.rstrip('/')}/chat", json={"message": q}, timeout=300)
            return r.status_code, r.json()

        return send, None
    from fastapi.testclient import TestClient

    from src.agent.main import app

    client = TestClient(app)
    client.__enter__()  # runs the app's startup (loads the knowledge base)

    def send(q):
        r = client.post("/chat", json={"message": q})
        return r.status_code, r.json()

    return send, client


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", type=Path, default=ROOT / "golden_set.jsonl")
    ap.add_argument("--out", type=Path, default=ROOT / "results.json")
    ap.add_argument("--url", help="evaluate a running agent instead of the in-process one")
    args = ap.parse_args()

    cases = load_cases(args.cases)
    send, client = make_sender(args.url)
    rows = []
    for case in cases:
        start = time.perf_counter()
        status, body = send(case["question"])
        seconds = time.perf_counter() - start
        checks = score(case, status, body)
        passed = all(checks.values())
        rows.append(
            {
                "id": case["id"],
                "category": case["category"],
                "lang": case["lang"],
                "passed": passed,
                "failed_checks": [k for k, v in checks.items() if not v],
                "seconds": round(seconds, 2),
                "prompt_tokens": body.get("prompt_tokens", 0),
                "completion_tokens": body.get("completion_tokens", 0),
                "answer": body.get("answer", body.get("detail", "")),
            }
        )
        print(
            f"{'PASS' if passed else 'FAIL'}  {case['id']:<22} {seconds:5.1f}s  {rows[-1]['failed_checks'] or ''}",
            flush=True,
        )
    if client:
        client.__exit__(None, None, None)

    cats = sorted({r["category"] for r in rows})
    answered = [r for r in rows if r["prompt_tokens"]]
    times = sorted(r["seconds"] for r in rows)
    summary = {
        "model": body.get("model"),
        "cases": len(rows),
        "pass_rate": round(sum(r["passed"] for r in rows) / len(rows), 3),
        "by_category": {c: round(statistics.mean(r["passed"] for r in rows if r["category"] == c), 3) for c in cats},
        "by_language": {
            lg: round(statistics.mean(r["passed"] for r in rows if r["lang"] == lg), 3)
            for lg in sorted({r["lang"] for r in rows})
        },
        "latency_p50_s": round(statistics.median(times), 2),
        "latency_p95_s": round(times[max(0, int(len(times) * 0.95) - 1)], 2),
        "avg_prompt_tokens": round(statistics.mean(r["prompt_tokens"] for r in answered), 1) if answered else 0,
        "avg_completion_tokens": round(statistics.mean(r["completion_tokens"] for r in answered), 1) if answered else 0,
    }
    args.out.write_text(json.dumps({"summary": summary, "cases": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
