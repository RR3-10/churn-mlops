"""API tests. Each test's docstring says what it protects."""

import pytest

from src.app import main


def test_health_ok(client):
    """/health answers 200 with a version, so Kubernetes probes know the pod is ready."""
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["model_version"]


def test_predict_contract(client, customer):
    """/predict returns exactly the promised fields with the right types."""
    r = client.post("/predict", json=customer)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"churn_probability", "will_churn", "model_version"}
    assert 0.0 <= body["churn_probability"] <= 1.0
    assert isinstance(body["will_churn"], bool)


def test_will_churn_matches_threshold(client, customer):
    """will_churn is the probability compared with the threshold, never something else."""
    body = client.post("/predict", json=customer).json()
    assert body["will_churn"] == (body["churn_probability"] >= main.THRESHOLD)


def test_prediction_is_deterministic(client, customer):
    """Same input, same answer: no randomness at serving time."""
    a = client.post("/predict", json=customer).json()
    b = client.post("/predict", json=customer).json()
    assert a == b


def test_risky_customer_scores_higher_than_loyal_one(client, customer):
    """Model sanity: a new, unhappy, monthly customer is riskier than a loyal two-year one."""
    loyal = {
        "tenure_months": 70,
        "monthly_charges": 25.0,
        "support_calls": 0,
        "contract": "two-year",
        "internet_service": "dsl",
    }
    risky = client.post("/predict", json=customer).json()["churn_probability"]
    safe = client.post("/predict", json=loyal).json()["churn_probability"]
    assert risky > safe


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenure_months", -1),
        ("tenure_months", "ten"),
        ("monthly_charges", 0),
        ("support_calls", -3),
        ("contract", "weekly"),
        ("internet_service", "satellite"),
    ],
)
def test_invalid_values_rejected(client, customer, field, value):
    """Input validation: impossible values get a clear 422, not a crash or a silly prediction."""
    assert client.post("/predict", json={**customer, field: value}).status_code == 422


def test_missing_field_rejected(client, customer):
    """A request without a required field is refused."""
    customer.pop("support_calls")
    assert client.post("/predict", json=customer).status_code == 422


def test_renamed_field_rejected(client, customer):
    """An upstream rename (monthly_fee) is refused loudly instead of being ignored."""
    customer["monthly_fee"] = customer.pop("monthly_charges")
    assert client.post("/predict", json=customer).status_code == 422


def test_edge_values_accepted(client, customer):
    """Boundary values that are legal still get a prediction."""
    edge = {**customer, "tenure_months": 0, "support_calls": 0, "internet_service": "none"}
    assert client.post("/predict", json=edge).status_code == 200


def test_health_503_without_model(client):
    """With no model loaded, /health says 503 so Kubernetes keeps traffic away from the pod."""
    saved = main.state.pop("model")
    try:
        assert client.get("/health").status_code == 503
        assert client.post("/predict", json={}).status_code in (422, 503)
    finally:
        main.state["model"] = saved


def test_docs_available(client):
    """The interactive documentation is served."""
    assert client.get("/docs").status_code == 200
