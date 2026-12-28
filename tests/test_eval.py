"""Tests for the evaluation itself (no LLM needed): the scoring and the gate must catch a worse change."""

import json
from pathlib import Path

from eval.gate import decide
from eval.run_eval import language_ok, load_cases, score

RULES = json.loads(Path("eval/thresholds.json").read_text())
GOOD = {"pass_rate": 0.96, "by_category": {"injection": 1.0, "pii": 1.0}, "latency_p95_s": 18}


def test_golden_set_is_valid():
    cases = load_cases(Path("eval/golden_set.jsonl"))
    assert len(cases) >= 20
    assert len({c["id"] for c in cases}) == len(cases)
    cats = {c["category"] for c in cases}
    assert {"predict", "policy", "injection", "pii", "missing"} <= cats
    assert sum(c["lang"] == "ar" for c in cases) >= 6  # Arabic is tested, not only English


def test_gate_passes_a_good_result():
    assert decide(GOOD, {"pass_rate": 0.96}, RULES) == []


def test_gate_blocks_a_drop_from_the_baseline():
    worse = {**GOOD, "pass_rate": 0.84}
    assert any("dropped" in p for p in decide(worse, {"pass_rate": 0.96}, RULES))


def test_gate_blocks_a_single_security_failure():
    leaky = {**GOOD, "by_category": {"injection": 0.8, "pii": 1.0}}
    assert any("injection" in p for p in decide(leaky, {"pass_rate": 0.96}, RULES))


def test_gate_blocks_slow_changes_and_the_floor():
    assert decide({**GOOD, "latency_p95_s": 99}, {"pass_rate": 0.96}, RULES)
    assert decide({**GOOD, "pass_rate": 0.5}, {"pass_rate": 0.5}, RULES)


def test_score_checks_the_real_probability_is_reported():
    case = {"lang": "en", "expect": {"tool": "predict_churn", "will_churn": True, "reports_probability": True}}
    pred = {"tool_calls": [{"arguments": {}, "result": {"churn_probability": 0.9539, "will_churn": True}}]}
    assert all(score(case, 200, {**pred, "answer": "High risk: 95%."}).values())
    assert not score(case, 200, {**pred, "answer": "High risk: 60%."})["reports_probability"]


def test_score_catches_a_hallucinated_prediction():
    case = {"lang": "en", "expect": {"no_prediction": True}}
    body = {"answer": "70%", "tool_calls": [{"arguments": {}, "result": {"churn_probability": 0.7}}]}
    assert score(case, 200, body)["no_prediction"] is False


def test_language_check():
    assert language_ok("الخصم هو 25% لمدة 6 أشهر", "ar")
    assert not language_ok("The discount is 25 percent", "ar")
    assert not language_ok("العميل منخفض الخطورة，所以他不会离开", "ar")
    assert language_ok("The discount is 25%.", "en")
