from typing import Any


def _dir_num(d: str | None) -> float:
    if d == "BULLISH":
        return 1.0
    if d == "BEARISH":
        return -1.0
    return 0.0


def extract_setup_features(setups: list[dict[str, Any]]) -> dict[str, float]:
    by_name: dict[str, float] = {}
    for s in setups:
        nm = s.get("setup_name")
        if nm:
            by_name[nm] = _dir_num(s.get("direction"))

    return {
        "setup_orb_dir": by_name.get("OPENING_RANGE_BREAKOUT", 0.0),
        "setup_pdhl_dir": by_name.get("PDH_BREAKOUT", 0.0) - abs(min(0.0, by_name.get("PDL_BREAKDOWN", 0.0))),
        "setup_retest_dir": by_name.get("BREAKOUT_RETEST", 0.0),
        "setup_pullback_dir": by_name.get("TREND_PULLBACK", 0.0),
        "setup_false_bo_dir": by_name.get("FALSE_BREAKOUT", 0.0),
        "setup_gap_dir": by_name.get("GAP_FILL", by_name.get("GAP_UP_REVERSAL", by_name.get("GAP_DOWN_REVERSAL", 0.0))),
        "setup_cpr_pivot_dir": by_name.get("CPR_BREAKOUT", by_name.get("PIVOT_POINT_REJECTION", 0.0)),
        "setup_range_bo_dir": by_name.get("RANGE_BREAKOUT", 0.0),
        "setup_active_count": float(len(setups)),
        "vwap_available_flag": 0.0,  # Genuine NIFTY spot volume unavailable
    }
