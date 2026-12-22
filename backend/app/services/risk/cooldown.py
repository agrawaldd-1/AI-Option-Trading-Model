from datetime import datetime, timezone

from app.models.risk import RiskCapitalAccount
from app.services.risk.configuration import RiskConfig


def check_cooldown_status(acct: RiskCapitalAccount, cfg: RiskConfig, as_of_ts: datetime) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if int(acct.consecutive_losses) >= cfg.cooldown.max_consecutive_losses:
        reasons.append("CONSECUTIVE_LOSS_LIMIT_REACHED")
    if acct.cooldown_until is not None:
        cd = acct.cooldown_until if acct.cooldown_until.tzinfo else acct.cooldown_until.replace(tzinfo=timezone.utc)
        ref = as_of_ts if as_of_ts.tzinfo else as_of_ts.replace(tzinfo=timezone.utc)
        if ref < cd:
            reasons.append("COOLDOWN_ACTIVE")
    return len(reasons) == 0, reasons
