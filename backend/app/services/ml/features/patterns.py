from datetime import datetime
from typing import Any


def extract_pattern_features(
    candlestick_pats: list[dict[str, Any]],
    chart_pats: list[dict[str, Any]],
    as_of: datetime,
    close_price: float,
) -> dict[str, float | None]:
    c_bull = sum(1 for p in candlestick_pats if p.get("direction") == "BULLISH")
    c_bear = sum(1 for p in candlestick_pats if p.get("direction") == "BEARISH")
    c_neut = sum(1 for p in candlestick_pats if p.get("direction") == "NEUTRAL")
    c_bars_since: float | None = None
    if candlestick_pats:
        latest_c = max(p["confirmed_at"] for p in candlestick_pats if p.get("confirmed_at") is not None)
        c_bars_since = max(0.0, (as_of - latest_c).total_seconds() / 300.0)

    cp_bull = sum(1 for p in chart_pats if p.get("breakout_direction") == "BULLISH")
    cp_bear = sum(1 for p in chart_pats if p.get("breakout_direction") == "BEARISH")
    # Causal retest confirmation ONLY: never read terminal retest_status
    cp_ret = sum(
        1 for p in chart_pats
        if p.get("retest_confirmed_at") is not None and p["retest_confirmed_at"] <= as_of
    )
    cp_max_geo = max((float(p.get("geometry_score") or 0.0) for p in chart_pats), default=0.0)
    cp_inv_dists = [
        abs(close_price - float(p["invalidation_level"])) / close_price
        for p in chart_pats
        if p.get("invalidation_level") is not None and close_price > 0
    ]
    cp_age: float | None = None
    if chart_pats:
        latest_cp = max(p["confirmed_at"] for p in chart_pats if p.get("confirmed_at") is not None)
        cp_age = max(0.0, (as_of - latest_cp).total_seconds() / 60.0)

    return {
        "cand_bull_count": float(c_bull),
        "cand_bear_count": float(c_bear),
        "cand_neutral_count": float(c_neut),
        "cand_net_score": float(c_bull - c_bear),
        "cand_bars_since_confirm": c_bars_since if c_bars_since is not None else -1.0,
        "cp_bull_count": float(cp_bull),
        "cp_bear_count": float(cp_bear),
        "cp_retest_confirmed_count": float(cp_ret),
        "cp_max_geometry_score": float(cp_max_geo),
        "cp_nearest_invalidation_pct": min(cp_inv_dists) if cp_inv_dists else -1.0,
        "cp_age_minutes": cp_age if cp_age is not None else -1.0,
    }
