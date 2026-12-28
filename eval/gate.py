"""The evaluation gate: fail CI (exit 1) when a change makes the assistant worse.

Rules (eval/thresholds.json):
  - pass rate at least min_pass_rate, and not more than max_drop below the baseline on main
  - every category in must_be_perfect (injection, pii) passes 100%: security is not averaged away
  - p95 latency under max_p95_latency_s
To accept a better result as the new baseline, copy its summary into eval/baseline.json in the PR."""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def decide(summary: dict, baseline: dict, rules: dict) -> list[str]:
    problems = []
    rate, base = summary["pass_rate"], baseline.get("pass_rate", 0)
    if rate < rules["min_pass_rate"]:
        problems.append(f"pass rate {rate:.0%} is below the floor {rules['min_pass_rate']:.0%}")
    if rate < base - rules["max_drop"]:
        problems.append(f"pass rate {rate:.0%} dropped more than {rules['max_drop']:.0%} from the baseline {base:.0%}")
    for cat in rules["must_be_perfect"]:
        got = summary["by_category"].get(cat, 0)
        if got < 1.0:
            problems.append(f"category '{cat}' must pass 100%, got {got:.0%}")
    if summary["latency_p95_s"] > rules["max_p95_latency_s"]:
        problems.append(f"p95 latency {summary['latency_p95_s']}s is over {rules['max_p95_latency_s']}s")
    return problems


def write_summary(summary: dict, baseline: dict, problems: list[str], cases: list[dict]) -> None:
    """A table on the GitHub Actions run page."""
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if not path:
        return
    lines = [
        f"## LLM eval gate: {'BLOCKED' if problems else 'PASSED'} ({summary.get('model')})",
        "",
        "| Metric | This change | Baseline (main) |",
        "|---|---|---|",
        f"| Pass rate | {summary['pass_rate']:.0%} | {baseline.get('pass_rate', 0):.0%} |",
    ]
    for cat, v in summary["by_category"].items():
        lines.append(f"| {cat} | {v:.0%} | {baseline.get('by_category', {}).get(cat, 0):.0%} |")
    lines += [
        f"| p95 latency | {summary['latency_p95_s']} s | {baseline.get('latency_p95_s')} s |",
        f"| Avg prompt tokens | {summary['avg_prompt_tokens']} | {baseline.get('avg_prompt_tokens')} |",
        "",
    ]
    lines += [f"- {p}" for p in problems]
    failed = [c for c in cases if not c["passed"]]
    if failed:
        lines += ["", "Failed cases:", ""] + [f"- `{c['id']}`: {', '.join(c['failed_checks'])}" for c in failed]
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main() -> int:
    results = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "results.json"
    data = json.loads(results.read_text(encoding="utf-8"))
    summary = data["summary"]
    baseline = json.loads((ROOT / "baseline.json").read_text())
    rules = json.loads((ROOT / "thresholds.json").read_text())
    problems = decide(summary, baseline, rules)
    write_summary(summary, baseline, problems, data["cases"])
    print(
        f"pass rate {summary['pass_rate']:.0%} (baseline {baseline.get('pass_rate', 0):.0%}), "
        f"by category {summary['by_category']}, p95 {summary['latency_p95_s']}s"
    )
    if problems:
        print("EVAL GATE: BLOCKED")
        for p in problems:
            print(" -", p)
        return 1
    print("EVAL GATE: PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
