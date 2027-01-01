"""Unit cost of the churn assistant, from MEASURED eval runs (eval/run_eval.py output).

    python scripts/measure_cost.py results-before.json results-after.json --price-per-hour 0.1664

For every run: average tokens and latency per answered request (from the golden set, real model,
real hardware), then the cost per request, per 1,000 requests and per 1 million tokens on a VM that
costs --price-per-hour. Ollama answers one request at a time (OLLAMA_NUM_PARALLEL=1), so one VM
serves 3600 / latency requests per hour at most. The quality (pass rate) of the same run is printed
next to the cost, so an optimisation that hurts quality is visible at once."""

import argparse
import json
import statistics
from pathlib import Path


def unit_costs(path: Path, price_per_hour: float) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    answered = [c for c in data["cases"] if c["prompt_tokens"]]  # blocked requests cost no LLM time
    latency = statistics.mean(c["seconds"] for c in answered)
    prompt = statistics.mean(c["prompt_tokens"] for c in answered)
    completion = statistics.mean(c["completion_tokens"] for c in answered)
    per_request = price_per_hour * latency / 3600
    return {
        "run": path.name,
        "model": data["summary"].get("model"),
        "pass_rate": data["summary"]["pass_rate"],
        "requests": len(answered),
        "avg_latency_s": round(latency, 2),
        "p95_latency_s": data["summary"]["latency_p95_s"],
        "avg_prompt_tokens": round(prompt),
        "avg_completion_tokens": round(completion),
        "requests_per_hour_per_vm": round(3600 / latency),
        "usd_per_1k_requests": round(per_request * 1000, 3),
        "usd_per_1m_tokens": round(per_request / (prompt + completion) * 1e6, 3),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("results", nargs="+", type=Path)
    ap.add_argument(
        "--price-per-hour",
        type=float,
        default=0.1664,
        help="VM price in USD per hour (default: Azure B4s v2, 4 vCPU / 16 GiB, see COST.md)",
    )
    args = ap.parse_args()
    rows = [unit_costs(p, args.price_per_hour) for p in args.results]
    cols = list(rows[0])
    print("| " + " | ".join(cols) + " |")
    print("|" + "---|" * len(cols))
    for r in rows:
        print("| " + " | ".join(str(r[c]) for c in cols) + " |")
    if len(rows) == 2:
        a, b = rows
        for k in ("avg_latency_s", "avg_prompt_tokens", "usd_per_1k_requests"):
            print(f"{k}: {a[k]} -> {b[k]} ({(b[k] - a[k]) / a[k]:+.0%})")
        print(f"pass_rate: {a['pass_rate']:.0%} -> {b['pass_rate']:.0%}")


if __name__ == "__main__":
    main()
