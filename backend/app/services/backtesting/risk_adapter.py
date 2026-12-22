from typing import Any

from sqlalchemy.orm import Session

from app.services.risk.engine import evaluate_risk_decision
from app.services.risk.schemas import RiskEvaluationRequest


def evaluate_risk_for_backtest(db: Session, req: RiskEvaluationRequest) -> dict[str, Any]:
    """Run Phase 12 risk checks in isolated HISTORICAL_REPLAY mode (never mutates operational accounts)."""
    return evaluate_risk_decision(db, req, persist=False)
