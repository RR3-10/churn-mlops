"""Promotion gate tests: the rules that decide which model may ship."""

from src.train.promote import LATENCY_BUDGET_MS, MIN_GAIN, decide, pick_best

CHAMPION = {"model": "logreg", "f1": 0.60, "auc": 0.80, "p95_latency_ms": 5.0}


def cand(**kw) -> dict:
    return {"model": "new", "f1": 0.65, "auc": 0.81, "p95_latency_ms": 5.0, **kw}


def test_first_good_model_is_promoted():
    """With no champion yet, a candidate that passes the floor becomes the first champion."""
    assert decide(cand(), None)[0] is True


def test_clearly_better_model_is_promoted():
    """A candidate that beats the champion's F1 by more than MIN_GAIN passes."""
    assert decide(cand(f1=CHAMPION["f1"] + MIN_GAIN + 0.01), CHAMPION)[0] is True


def test_tiny_gain_is_blocked():
    """A gain smaller than MIN_GAIN is noise: the champion stays."""
    ok, reason = decide(cand(f1=CHAMPION["f1"] + MIN_GAIN / 2), CHAMPION)
    assert ok is False and "not" in reason


def test_worse_model_is_blocked():
    """A worse model never replaces the champion."""
    assert decide(cand(f1=0.55), CHAMPION)[0] is False


def test_auc_guardrail_blocks_f1_only_gain():
    """A better F1 that comes with a much worse AUC is blocked."""
    assert decide(cand(f1=0.70, auc=0.70), CHAMPION)[0] is False


def test_slow_model_is_blocked():
    """A model over the latency budget is blocked, however accurate."""
    assert decide(cand(f1=0.9, p95_latency_ms=LATENCY_BUDGET_MS + 1), CHAMPION)[0] is False


def test_pick_best_ignores_slow_candidates():
    """The fastest-enough candidate with the best F1 is chosen, not the slow winner."""
    runs = [cand(model="slow", f1=0.9, p95_latency_ms=999), cand(model="ok", f1=0.7), cand(model="meh", f1=0.6)]
    assert pick_best(runs)["model"] == "ok"
    assert pick_best([cand(p95_latency_ms=999)]) is None
