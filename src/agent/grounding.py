"""Tool-argument grounding: the LLM may only send /predict values the user actually gave.

Small models fill missing fields with invented values (tested: "a customer of 10 months" made the
model invent the bill, the contract and the internet type). Before the tool runs, every argument
is checked against the question; ungrounded fields are reported back so the agent asks for them."""

import re

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

SYNONYMS = {
    "contract": {
        "month-to-month": ["month-to-month", "month to month", "monthly contract", "no contract", "شهري", "شهر بشهر"],
        "one-year": ["one-year", "one year", "1-year", "1 year", "annual", "yearly", "سنة واحدة", "سنوي", "عام واحد"],
        "two-year": ["two-year", "two year", "2-year", "2 year", "سنتين", "عامين", "سنتان"],
    },
    "internet_service": {
        "fiber": ["fiber", "fibre", "فايبر", "ألياف", "الياف"],
        "dsl": ["dsl"],
        "none": ["no internet", "without internet", "none", "بدون انترنت", "بدون إنترنت", "لا يوجد انترنت"],
    },
}
ZERO_WORDS = ["0", "no ", "never", "zero", "none", "لم", "لا ", "بدون", "صفر"]


def _number_in(value, text: str) -> bool:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return False
    numbers = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", text)}
    return v in numbers


def ungrounded_fields(args: dict, question: str) -> list[str]:
    """The tool arguments that do not appear in the user's question."""
    text = question.lower().translate(ARABIC_DIGITS)
    missing = []
    for name in ("tenure_months", "monthly_charges", "support_calls"):
        value = args.get(name)
        ok = _number_in(value, text)
        if not ok and name == "support_calls" and str(value) in ("0", "0.0"):
            ok = any(w in text for w in ZERO_WORDS)
        if not ok:
            missing.append(name)
    for name, options in SYNONYMS.items():
        value = str(args.get(name, "")).lower()
        if not any(word in text for word in options.get(value, [])):
            missing.append(name)
    return missing
