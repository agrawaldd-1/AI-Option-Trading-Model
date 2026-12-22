from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.market_data.services.trading_calendar import is_nse_trading_day
from app.services.risk.configuration import RiskConfig

IST = ZoneInfo("Asia/Kolkata")


def check_session_and_expiry(
    *,
    decision_timestamp: datetime,
    available_at: datetime,
    as_of_timestamp: datetime,
    expiry_date: date | None,
    cfg: RiskConfig,
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    sc = cfg.session_and_expiry
    dec = decision_timestamp if decision_timestamp.tzinfo else decision_timestamp.replace(tzinfo=timezone.utc)
    av = available_at if available_at.tzinfo else available_at.replace(tzinfo=timezone.utc)
    as_of = as_of_timestamp if as_of_timestamp.tzinfo else as_of_timestamp.replace(tzinfo=timezone.utc)

    if av < (dec + timedelta(minutes=5)):
        reasons.append("INCOMPLETE_5M_CANDLE")
    if av > as_of or dec > as_of:
        reasons.append("LOOKAHEAD_TIMESTAMP_VIOLATION")
    if (as_of - av) > timedelta(minutes=sc.max_data_staleness_minutes):
        reasons.append("STALE_MARKET_DATA")

    ist_dt = as_of.astimezone(IST)
    if not is_nse_trading_day(ist_dt.date()):
        reasons.append("NON_TRADING_CALENDAR_DAY")

    hm = ist_dt.strftime("%H:%M")
    if hm < sc.entry_start_ist:
        reasons.append("BEFORE_SESSION_ENTRY_WINDOW")
    if hm > sc.entry_cutoff_ist:
        reasons.append("AFTER_ENTRY_CUTOFF")
    if hm >= sc.mandatory_square_off_ist:
        reasons.append("AFTER_MANDATORY_SQUARE_OFF")

    if expiry_date is not None:
        if expiry_date < ist_dt.date():
            reasons.append("CONTRACT_EXPIRED")
        elif expiry_date == ist_dt.date():
            if not sc.allow_expiry_day_trades:
                reasons.append("EXPIRY_DAY_TRADING_DISALLOWED")
            elif hm > sc.expiry_day_cutoff_ist:
                reasons.append("AFTER_EXPIRY_DAY_CUTOFF")

    return len(reasons) == 0, reasons
