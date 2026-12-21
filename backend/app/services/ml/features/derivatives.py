from datetime import date, datetime
from typing import Any

from app.market_data.services.trading_calendar import is_nse_trading_day
from app.services.patterns.geometry import IST


def _trading_days_diff(start_d: date, end_d: date) -> int:
    if end_d <= start_d:
        return 0
    from datetime import timedelta

    cnt = 0
    cur = start_d + timedelta(days=1)
    while cur <= end_d:
        if is_nse_trading_day(cur):
            cnt += 1
        cur += timedelta(days=1)
    return cnt


def extract_derivatives_features(
    deriv_ctx: dict[str, Any] | None,
    as_of: datetime,
    spot_close: float,
) -> dict[str, float | None]:
    if not deriv_ctx:
        return {
            "deriv_pcr_oi": None,
            "deriv_pcr_volume": None,
            "deriv_pcr_oi_change": None,
            "deriv_atm_iv": None,
            "deriv_expected_move_pct": None,
            "deriv_max_pain_dist_pct": None,
            "deriv_days_to_expiry": None,
            "deriv_age_trading_sessions": None,
            "deriv_available_flag": 0.0,
        }

    as_of_d = as_of.astimezone(IST).date()
    exp_d = deriv_ctx.get("expiry")
    tr_d = deriv_ctx.get("trading_date")
    dte = float((exp_d - as_of_d).days) if isinstance(exp_d, date) else None
    age_sess = float(_trading_days_diff(tr_d, as_of_d)) if isinstance(tr_d, date) else None
    mp = deriv_ctx.get("max_pain_strike")
    em = deriv_ctx.get("expected_move_points")

    return {
        "deriv_pcr_oi": float(deriv_ctx["pcr_oi"]) if deriv_ctx.get("pcr_oi") is not None else None,
        "deriv_pcr_volume": float(deriv_ctx["pcr_volume"]) if deriv_ctx.get("pcr_volume") is not None else None,
        "deriv_pcr_oi_change": float(deriv_ctx["pcr_oi_change"]) if deriv_ctx.get("pcr_oi_change") is not None else None,
        "deriv_atm_iv": float(deriv_ctx["atm_iv"]) if deriv_ctx.get("atm_iv") is not None else None,
        "deriv_expected_move_pct": (float(em) / spot_close) if (em is not None and spot_close > 0) else None,
        "deriv_max_pain_dist_pct": ((spot_close - float(mp)) / float(mp)) if (mp is not None and float(mp) > 0) else None,
        "deriv_days_to_expiry": dte,
        "deriv_age_trading_sessions": age_sess,
        "deriv_available_flag": 1.0,
    }
