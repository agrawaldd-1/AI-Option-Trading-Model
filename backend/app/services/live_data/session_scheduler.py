from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from app.market_data.services.trading_calendar import is_nse_trading_day

IST = ZoneInfo("Asia/Kolkata")


def get_market_session_state(now_utc: datetime | None = None) -> dict[str, str | bool]:
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    ist_dt = now.astimezone(IST)
    trading_day = is_nse_trading_day(ist_dt.date())
    t = ist_dt.time()
    is_open = trading_day and (time(9, 15) <= t <= time(15, 30))
    return {
        "ist_timestamp": ist_dt.isoformat(),
        "is_trading_day": trading_day,
        "market_open": is_open,
        "session_state": "OPEN" if is_open else "CLOSED",
    }
