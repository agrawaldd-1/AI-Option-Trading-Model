from datetime import date, datetime, time
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def classify_expiry_from_recorded_expiries(
    expiry: date,
    recorded_expiries: list[date],
) -> str:
    """
    Classify expiry as MONTHLY or WEEKLY strictly from observed exchange expiries
    (last recorded expiry of its calendar month = MONTHLY, else WEEKLY).
    Never generates artificial expiries.
    """
    same_month = [e for e in recorded_expiries if e.year == expiry.year and e.month == expiry.month]
    if not same_month:
        return "UNKNOWN"
    return "MONTHLY" if expiry == max(same_month) else "WEEKLY"


def compute_eod_available_at(trading_date: date, ist_hour: int = 18, ist_minute: int = 0) -> datetime:
    """Conservative EOD publication timestamp (18:00 IST) converted to UTC."""
    return datetime.combine(trading_date, time(ist_hour, ist_minute), tzinfo=IST).astimezone(UTC)


def compute_expiry_timestamp_utc(expiry: date, ist_hour: int = 15, ist_minute: int = 30) -> datetime:
    """NSE F&O expiry settlement timestamp (15:30 IST) in UTC."""
    return datetime.combine(expiry, time(ist_hour, ist_minute), tzinfo=IST).astimezone(UTC)
