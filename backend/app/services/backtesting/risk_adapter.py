from typing import Any

from sqlalchemy.orm import Session

from app.services.backtesting.portfolio import IsolatedPortfolioState
from app.services.risk.engine import evaluate_risk_decision
from app.services.risk.schemas import RiskEvaluationRequest


def evaluate_risk_for_backtest(
    db: Session,
    req: RiskEvaluationRequest,
    portfolio: IsolatedPortfolioState | None = None,
) -> dict[str, Any]:
    """
    Run Phase 12 risk checks using the actual isolated per-run portfolio state
    (available cash, unrealized P&L, daily/weekly limits, cooldown, drawdown).
    """
    acct_override = portfolio.to_risk_capital_account(req.account_uid, "1.0.1") if portfolio is not None else None
    return evaluate_risk_decision(db, req, persist=False, account_override=acct_override)
