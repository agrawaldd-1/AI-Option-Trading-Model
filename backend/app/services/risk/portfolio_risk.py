from typing import Any

from app.models.risk import RiskCapitalAccount
from app.services.risk.configuration import RiskConfig
from app.services.risk.exposure import check_portfolio_exposure


def evaluate_portfolio_risk(
    acct: RiskCapitalAccount,
    cfg: RiskConfig,
    proposed_capital_inr: float = 0.0,
    proposed_premium_inr: float = 0.0,
) -> tuple[bool, list[str], dict[str, Any]]:
    return check_portfolio_exposure(acct, cfg, proposed_capital_inr, proposed_premium_inr)
