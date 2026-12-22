from typing import Any
from sqlalchemy.orm import Session

from app.services.broker.fyers.authentication import get_auth_status
from app.services.broker.fyers.rate_limiter import check_expired_fo_daily_quota


def get_broker_health(db: Session) -> dict[str, Any]:
    auth = get_auth_status(db)
    quota = check_expired_fo_daily_quota(db)
    return {
        **auth,
        "expired_fo_quota": quota,
        "market_data_only": True,
        "execution_authorized": False,
    }
