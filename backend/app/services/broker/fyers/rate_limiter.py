from datetime import date
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.live_data import ExpiredOptionsDownloadCheckpoint
from app.services.broker.fyers.configuration import get_fyers_plan_limits


def check_expired_fo_daily_quota(db: Session) -> dict[str, int | bool]:
    limits = get_fyers_plan_limits()
    today = date.today()
    used = int(
        db.execute(
            select(func.coalesce(func.sum(ExpiredOptionsDownloadCheckpoint.daily_requests_used), 0)).where(
                func.date(ExpiredOptionsDownloadCheckpoint.updated_at) == today
            )
        ).scalar_one()
    )
    return {
        "daily_limit": limits.expired_fo_daily_requests,
        "used_today": used,
        "remaining_today": max(0, limits.expired_fo_daily_requests - used),
        "quota_available": used < limits.expired_fo_daily_requests,
    }
