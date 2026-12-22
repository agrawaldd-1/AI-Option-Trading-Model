from app.models.risk import RiskCapitalAccount
from app.services.risk.configuration import RiskConfig


def check_daily_and_weekly_limits(acct: RiskCapitalAccount, cfg: RiskConfig) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    equity = max(float(acct.total_equity), 1e-9)
    if float(acct.daily_realized_pnl) <= -(equity * cfg.capital.max_daily_loss_pct):
        reasons.append("DAILY_LOSS_LIMIT_BREACHED")
    if float(acct.weekly_realized_pnl) <= -(equity * cfg.capital.max_weekly_loss_pct):
        reasons.append("WEEKLY_LOSS_LIMIT_BREACHED")
    if int(acct.daily_trades_count) >= cfg.capital.max_trades_per_session:
        reasons.append("MAX_TRADES_PER_SESSION_REACHED")
    return len(reasons) == 0, reasons
