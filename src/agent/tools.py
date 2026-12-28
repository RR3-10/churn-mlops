"""The agent's tool: predict_churn calls the Part 1 service (POST /predict). The schema below is
what the LLM sees; the field names and allowed values match the Part 1 API exactly."""

import httpx

PREDICT_TOOL = {
    "type": "function",
    "function": {
        "name": "predict_churn",
        "description": (
            "Predict whether ONE customer will churn (leave). Call it whenever the user describes a customer "
            "and asks about their churn risk. Returns churn_probability (0-1) and will_churn."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "tenure_months": {"type": "integer", "description": "Months as a customer (0-120)"},
                "monthly_charges": {"type": "number", "description": "Monthly bill in JOD (above 0, up to 500)"},
                "support_calls": {"type": "integer", "description": "Support calls made (0-50)"},
                "contract": {"type": "string", "enum": ["month-to-month", "one-year", "two-year"]},
                "internet_service": {"type": "string", "enum": ["fiber", "dsl", "none"]},
            },
            "required": ["tenure_months", "monthly_charges", "support_calls", "contract", "internet_service"],
        },
    },
}

TOOLS = [PREDICT_TOOL]
FIELDS = list(PREDICT_TOOL["function"]["parameters"]["properties"])


def clean_arguments(args: dict) -> dict:
    """Keep only the fields /predict accepts (it rejects unknown fields) and fix obvious types:
    small models sometimes send "12" instead of 12 or "Month-to-month" instead of "month-to-month"."""
    out = {}
    for name in FIELDS:
        if name not in args:
            continue
        value = args[name]
        try:
            if name in ("tenure_months", "support_calls"):
                value = int(float(value))
            elif name == "monthly_charges":
                value = float(value)
            else:
                value = str(value).strip().lower().replace(" ", "-")
        except (TypeError, ValueError):
            pass  # leave it as it is: /predict will reject it with a clear 422
        out[name] = value
    return out


def risk_level(probability: float) -> str:
    """The risk levels of knowledge/retention_policy.md, so the agent can look up the matching offer."""
    if probability >= 0.70:
        return "high"
    if probability >= 0.50:
        return "medium"
    return "low"


def predict_churn(base_url: str, args: dict, timeout_s: float = 5) -> dict:
    """Call /predict. Never raises: an error comes back as {"error": ...} so the LLM can tell the user."""
    payload = clean_arguments(args)
    try:
        r = httpx.post(f"{base_url.rstrip('/')}/predict", json=payload, timeout=timeout_s)
    except httpx.HTTPError as exc:
        return {"error": f"prediction service unavailable: {type(exc).__name__}"}
    if r.status_code == 422:
        missing = sorted(set(FIELDS) - set(payload))
        return {"error": "invalid customer data", "missing_fields": missing, "detail": r.json().get("detail")}
    if r.status_code != 200:
        return {"error": f"prediction service returned HTTP {r.status_code}"}
    out = r.json()
    out["risk_level"] = risk_level(out["churn_probability"])
    out["churn_percent"] = f"{out['churn_probability'] * 100:.0f}%"  # ready to quote: small models round badly
    return out
