from typing import Any

from app.models.risk import RiskCapitalAccount
from app.services.risk.configuration import RiskConfig


def check_portfolio_exposure(
    acct: RiskCapitalAccount,
    cfg: RiskConfig,
    proposed_capital_inr: float,
    proposed_premium_inr: float,
) -> tuple[bool, list[str], dict[str, Any]]:
    reasons: list[str] = []
    equity = max(float(acct.total_equity), 1e-9)
    new_used = float(acct.used_capital) + float(acct.reserved_capital) + proposed_capital_inr
    new_prem = float(acct.used_capital) + proposed_premium_inr
    if proposed_capital_inr > float(acct.available_cash):
        reasons.append("INSUFFICIENT_AVAILABLE_CASH")
    if (new_used / equity) > cfg.capital.max_capital_exposure_pct:
        reasons.append("MAX_CAPITAL_EXPOSURE_BREACHED")
    if (new_prem / equity) > cfg.capital.max_premium_exposure_pct:
        reasons.append("MAX_PREMIUM_EXPOSURE_BREACHED")
    if int(acct.open_positions_count) >= cfg.capital.max_open_positions:
        reasons.append("MAX_CONCURRENT_POSITIONS_REACHED")
    return (
        len(reasons) == 0,
        reasons,
        {
            "projected_capital_exposure_pct": round(new_used / equity, 4),
            "projected_premium_exposure_pct": round(new_prem / equity, 4),
            "open_positions_count": int(acct.open_positions_count),
        },
    )
