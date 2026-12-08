from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.app.main import MODEL_DIR, app
from src.train.train import train

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def trained_model() -> Path:
    """Train the baseline once if no model exists yet (for example on a fresh CI runner)."""
    if not (MODEL_DIR / "model.joblib").exists():
        train(ROOT / "data" / "churn_v1.csv", MODEL_DIR)
    return MODEL_DIR


@pytest.fixture()
def client():
    with TestClient(app) as c:  # "with" runs the startup that loads the model
        yield c


@pytest.fixture()
def customer() -> dict:
    return {
        "tenure_months": 3,
        "monthly_charges": 89.5,
        "support_calls": 4,
        "contract": "month-to-month",
        "internet_service": "fiber",
    }
