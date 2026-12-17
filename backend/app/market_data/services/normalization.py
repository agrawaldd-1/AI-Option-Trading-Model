from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
NSE_OPEN_TIME = time(9, 15)
NSE_CLOSE_TIME = time(15, 30)


def ensure_utc(dt: datetime, source_tz: str = "Asia/Kolkata") -> datetime:
    """Convert naive or zoned datetime into timezone-aware UTC."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(source_tz))
    return dt.astimezone(timezone.utc)


def to_ist(dt: datetime) -> datetime:
    """Convert a datetime to Asia/Kolkata timezone."""
    return ensure_utc(dt).astimezone(IST)


def is_within_nse_session(dt: datetime) -> bool:
    """Check whether a timestamp falls within standard NSE equity/F&O hours (09:15-15:30 IST)."""
    ist_dt = to_ist(dt)
    if ist_dt.weekday() >= 5:
        return False
    t = ist_dt.time()
    return NSE_OPEN_TIME <= t <= NSE_CLOSE_TIME
