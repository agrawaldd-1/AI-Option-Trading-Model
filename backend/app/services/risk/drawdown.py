from app.models.risk import RiskCapitalAccount
from app.services.risk.configuration import RiskConfig


def check_drawdown_limit(acct: RiskCapitalAccount, cfg: RiskConfig) -> tuple[bool, list[str]]:
    dd = float(acct.current_drawdown_pct)
    if dd >= cfg.capital.max_portfolio_drawdown_pct:
        return False, ["MAX_PORTFOLIO_DRAWDOWN_BREACHED"]
    return True, []
