"""The data contract: the one place that says which columns the churn model needs.

Training, the API and the tests all import from here, so they can never disagree.
"""

import pandas as pd

NUMERIC = ["tenure_months", "monthly_charges", "support_calls"]
CATEGORICAL = ["contract", "internet_service"]
FEATURES = NUMERIC + CATEGORICAL
TARGET = "churn"

CONTRACTS = ["month-to-month", "one-year", "two-year"]
INTERNET_SERVICES = ["fiber", "dsl", "none"]

# Columns that an upstream team renamed, mapped back to the names the model expects.
# churn_v2.csv calls monthly_charges "monthly_fee".
RENAMES: dict[str, str] = {"monthly_fee": "monthly_charges"}


class SchemaError(ValueError):
    """Raised when a data file does not match the contract."""


def validate(df: pd.DataFrame, need_target: bool = True) -> pd.DataFrame:
    """Apply known renames, then fail loudly if a required column is missing."""
    df = df.rename(columns=RENAMES)
    required = FEATURES + ([TARGET] if need_target else [])
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise SchemaError(f"Missing columns {missing}. Columns found: {list(df.columns)}")
    return df
