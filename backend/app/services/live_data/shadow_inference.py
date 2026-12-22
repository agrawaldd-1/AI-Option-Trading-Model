from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.services.ml.inference import run_authoritative_frozen_decision


def run_shadow_ml_inference(db: Session, *, as_of_timestamp: datetime | None = None) -> dict[str, Any]:
    """
    Execute research-only shadow inference using the frozen 11d5.1.0 model.
    Never generates orders or exposes independent holdout outcome metrics.
    """
    if as_of_timestamp is None:
        return run_authoritative_frozen_decision(db, mode="LATEST", horizon_minutes=15, persist_audit=True)
    return run_authoritative_frozen_decision(
        db, mode="HISTORICAL_REPLAY", as_of_timestamp=as_of_timestamp, horizon_minutes=15, persist_audit=True
    )
