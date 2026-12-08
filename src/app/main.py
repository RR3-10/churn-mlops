"""FastAPI service that predicts customer churn.

Run locally:
    uvicorn src.app.main:app --port 8000
Then open http://localhost:8000/docs
"""

import json
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import joblib
import pandas as pd
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from src import schema

MODEL_DIR = Path(os.getenv("MODEL_DIR", "models"))
THRESHOLD = float(os.getenv("CHURN_THRESHOLD", "0.5"))

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("churn-api")

# Filled once at startup, so no request ever waits for the model to load.
state: dict = {}


def load_model(model_dir: Path = MODEL_DIR) -> tuple[object, dict]:
    """Load the model and its metadata. Only load model files that we built ourselves."""
    model = joblib.load(model_dir / "model.joblib")
    meta_path = model_dir / "metadata.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    return model, meta


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        state["model"], state["meta"] = load_model()
        log.info("model loaded: version=%s", state["meta"].get("model_version", "unknown"))
    except FileNotFoundError:
        # Stay up but report 503 on /health, so Kubernetes never sends traffic here.
        log.error("no model found in %s", MODEL_DIR)
    yield
    state.clear()


app = FastAPI(title="Churn Prediction API", version="1.0.0", lifespan=lifespan)


class Customer(BaseModel):
    """One customer. Field names match the training data columns."""

    model_config = ConfigDict(
        extra="forbid",  # an unknown or renamed field is a 422, never silently ignored
        json_schema_extra={
            "example": {
                "tenure_months": 3,
                "monthly_charges": 89.5,
                "support_calls": 4,
                "contract": "month-to-month",
                "internet_service": "fiber",
            }
        },
    )

    tenure_months: int = Field(ge=0, le=120, description="Months as a customer")
    monthly_charges: float = Field(gt=0, le=500, description="Monthly bill")
    support_calls: int = Field(ge=0, le=50, description="Support calls made")
    contract: Literal["month-to-month", "one-year", "two-year"]
    internet_service: Literal["fiber", "dsl", "none"]


class Prediction(BaseModel):
    churn_probability: float = Field(ge=0, le=1)
    will_churn: bool
    model_version: str


def model_version() -> str:
    return str(state.get("meta", {}).get("model_version", "unknown"))


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    ms = (time.perf_counter() - start) * 1000
    log.info("%s %s %s %.1fms", request.method, request.url.path, response.status_code, ms)
    return response


@app.get("/")
def root() -> dict:
    return {"service": "churn-api", "docs": "/docs", "health": "/health"}


@app.get("/health")
def health() -> dict:
    """Liveness and readiness: 200 only when a model is loaded."""
    if "model" not in state:
        raise HTTPException(status_code=503, detail="model not loaded")
    return {"status": "ok", "model_version": model_version()}


@app.post("/predict", response_model=Prediction)
def predict(customer: Customer) -> Prediction:
    if "model" not in state:
        raise HTTPException(status_code=503, detail="model not loaded")
    X = pd.DataFrame([customer.model_dump()])[schema.FEATURES]
    proba = float(state["model"].predict_proba(X)[0, 1])
    return Prediction(
        churn_probability=round(proba, 4),
        will_churn=proba >= THRESHOLD,
        model_version=model_version(),
    )
