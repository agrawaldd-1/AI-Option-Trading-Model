from datetime import date, datetime, timedelta, timezone

HOLDOUT_CUTOFF_DATE_IST = date(2026, 11, 9)


def validate_point_in_time_timestamps(
    *,
    decision_timestamp: datetime,
    available_at: datetime,
    quote_timestamp: datetime,
    execution_timestamp: datetime,
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    dec = decision_timestamp if decision_timestamp.tzinfo else decision_timestamp.replace(tzinfo=timezone.utc)
    av = available_at if available_at.tzinfo else available_at.replace(tzinfo=timezone.utc)
    qt = quote_timestamp if quote_timestamp.tzinfo else quote_timestamp.replace(tzinfo=timezone.utc)
    ex = execution_timestamp if execution_timestamp.tzinfo else execution_timestamp.replace(tzinfo=timezone.utc)

    if av < (dec + timedelta(minutes=5)):
        reasons.append("INCOMPLETE_CANDLE_BEFORE_DECISION")
    if qt > ex:
        reasons.append("FUTURE_OPTION_QUOTE_LEAKAGE")
    if ex < av:
        reasons.append("EXECUTION_BEFORE_DECISION_AVAILABILITY")
    if dec.date() > HOLDOUT_CUTOFF_DATE_IST:
        reasons.append("INDEPENDENT_HOLDOUT_EXCLUDED")
    return len(reasons) == 0, reasons
