import math

from app.models.risk import RiskCapitalAccount
from app.services.risk.configuration import RiskConfig


def check_daily_and_weekly_limits(acct: RiskCapitalAccount, cfg: RiskConfig) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    vals = (acct.total_equity, acct.daily_realized_pnl, acct.weekly_realized_pnl, acct.unrealized_pnl)
    if any(v is None or not math.isfinite(float(v)) for v in vals):
        return False, ["NON_FINITE_ACCOUNT_PNL"]
    equity = max(float(acct.total_equity), 1e-9)
    unrealized_loss = min(float(acct.unrealized_pnl), 0.0)
    effective_daily_pnl = float(acct.daily_realized_pnl) + unrealized_loss
    effective_weekly_pnl = float(acct.weekly_realized_pnl) + unrealized_loss
    if effective_daily_pnl <= -(equity * cfg.capital.max_daily_loss_pct):
        reasons.append("DAILY_LOSS_LIMIT_BREACHED")
    if effective_weekly_pnl <= -(equity * cfg.capital.max_weekly_loss_pct):
        reasons.append("WEEKLY_LOSS_LIMIT_BREACHED")
    if int(acct.daily_trades_count) >= cfg.capital.max_trades_per_session:
        reasons.append("MAX_TRADES_PER_SESSION_REACHED")
    return len(reasons) == 0, reasons
