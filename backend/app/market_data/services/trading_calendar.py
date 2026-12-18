from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.market_data.services.normalization import to_ist
from app.models.market_candle import MarketCandle

# Core NSE Equity/F&O holidays (2021-2026)
NSE_HOLIDAYS: set[date] = {
    # 2021
    date(2021, 1, 26), date(2021, 3, 11), date(2021, 3, 29), date(2021, 4, 2),
    date(2021, 4, 14), date(2021, 4, 21), date(2021, 5, 13), date(2021, 7, 21),
    date(2021, 8, 19), date(2021, 9, 10), date(2021, 10, 15), date(2021, 11, 4),
    date(2021, 11, 5), date(2021, 11, 19),
    # 2022
    date(2022, 1, 26), date(2022, 3, 1), date(2022, 3, 18), date(2022, 4, 14),
    date(2022, 4, 15), date(2022, 5, 3), date(2022, 8, 9), date(2022, 8, 15),
    date(2022, 8, 31), date(2022, 10, 5), date(2022, 10, 24), date(2022, 10, 26),
    date(2022, 11, 8),
    # 2023
    date(2023, 1, 26), date(2023, 3, 7), date(2023, 3, 30), date(2023, 4, 4),
    date(2023, 4, 7), date(2023, 4, 14), date(2023, 5, 1), date(2023, 6, 29),
    date(2023, 8, 15), date(2023, 9, 19), date(2023, 10, 2), date(2023, 10, 24),
    date(2023, 11, 14), date(2023, 11, 27), date(2023, 12, 25),
    # 2024
    date(2024, 1, 22), date(2024, 1, 26), date(2024, 3, 8), date(2024, 3, 25),
    date(2024, 3, 29), date(2024, 4, 11), date(2024, 4, 17), date(2024, 5, 1),
    date(2024, 5, 20), date(2024, 6, 17), date(2024, 7, 17), date(2024, 8, 15),
    date(2024, 10, 2), date(2024, 11, 1), date(2024, 11, 15), date(2024, 11, 20),
    date(2024, 12, 25),
    # 2025
    date(2025, 2, 26), date(2025, 3, 14), date(2025, 3, 31), date(2025, 4, 10),
    date(2025, 4, 14), date(2025, 4, 18), date(2025, 5, 1), date(2025, 8, 15),
    date(2025, 8, 27), date(2025, 10, 2), date(2025, 10, 21), date(2025, 10, 22),
    date(2025, 11, 5), date(2025, 12, 25),
    # 2026
    date(2026, 1, 15), date(2026, 1, 26), date(2026, 3, 3), date(2026, 3, 26), date(2026, 3, 31),
    date(2026, 4, 3), date(2026, 4, 14), date(2026, 5, 1), date(2026, 5, 28),
    date(2026, 6, 26), date(2026, 9, 14), date(2026, 10, 2), date(2026, 10, 20),
    date(2026, 11, 10), date(2026, 11, 24), date(2026, 12, 25),
}


def is_nse_trading_day(d: date) -> bool:
    """Return True if date is a standard NSE weekday non-holiday."""
    return d.weekday() < 5 and d not in NSE_HOLIDAYS


def list_expected_trading_days(start_date: date, end_date: date) -> list[date]:
    days: list[date] = []
    cur = start_date
    while cur <= end_date:
        if is_nse_trading_day(cur):
            days.append(cur)
        cur += timedelta(days=1)
    return days


def find_missing_trading_sessions(
    db: Session,
    instrument_id: int,
    timeframe: str,
    start_date: date,
    end_date: date,
) -> dict[str, object]:
    """Compare expected NSE trading days against actual stored candle dates."""
    rows = db.execute(
        select(MarketCandle.timestamp).where(
            MarketCandle.instrument_id == instrument_id,
            MarketCandle.timeframe == timeframe,
        )
    ).scalars().all()

    present_dates = {to_ist(ts).date() for ts in rows}
    expected_dates = list_expected_trading_days(start_date, end_date)
    missing = [d.isoformat() for d in expected_dates if d not in present_dates]

    return {
        "instrument_id": instrument_id,
        "timeframe": timeframe,
        "expected_sessions": len(expected_dates),
        "present_sessions": len(expected_dates) - len(missing),
        "missing_sessions_count": len(missing),
        "missing_dates": missing[:100],
    }
