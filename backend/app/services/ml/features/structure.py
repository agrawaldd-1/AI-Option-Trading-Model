from typing import Any


def _struct_num(s: str | None) -> float:
    if s == "BULLISH":
        return 1.0
    if s == "BEARISH":
        return -1.0
    return 0.0


def _is_bull_event(val: Any) -> bool:
    return val in (1, 1.0, "1", "BULLISH")


def _is_bear_event(val: Any) -> bool:
    return val in (-1, -1.0, "-1", "BEARISH")


def extract_structure_features(
    s_5m: dict[str, Any] | None,
    s_15m: str | None,
    s_1h: str | None,
    s_1d: str | None,
    f_5m: dict[str, Any] | None,
    close_price: float,
) -> dict[str, float | None]:
    sh = (s_5m or {}).get("last_swing_high")
    sl = (s_5m or {}).get("last_swing_low")
    pdz = (s_5m or {}).get("premium_discount_zone")
    pd_num = 1.0 if pdz == "DISCOUNT" else (-1.0 if pdz == "PREMIUM" else 0.0)
    bos = (f_5m or {}).get("bos_event")
    choch = (f_5m or {}).get("choch_event")

    return {
        "struct_5m_num": _struct_num((s_5m or {}).get("structure_state")),
        "struct_15m_num": _struct_num(s_15m),
        "struct_1h_num": _struct_num(s_1h),
        "struct_1d_num": _struct_num(s_1d),
        "dist_last_swing_high_pct": ((close_price - float(sh)) / float(sh)) if (sh and float(sh) > 0) else None,
        "dist_last_swing_low_pct": ((close_price - float(sl)) / float(sl)) if (sl and float(sl) > 0) else None,
        "premium_discount_num": pd_num,
        "active_bos_bull": 1.0 if _is_bull_event(bos) else 0.0,
        "active_bos_bear": 1.0 if _is_bear_event(bos) else 0.0,
        "active_choch_bull": 1.0 if _is_bull_event(choch) else 0.0,
        "active_choch_bear": 1.0 if _is_bear_event(choch) else 0.0,
    }
