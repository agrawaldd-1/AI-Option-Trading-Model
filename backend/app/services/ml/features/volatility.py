from typing import Any


_REGIME_MAP = {
    "LOW_VOLATILITY": 0.0,
    "NORMAL_VOLATILITY": 1.0,
    "HIGH_VOLATILITY": 2.0,
    "EXTREME_VOLATILITY": 3.0,
}


def extract_volatility_features(
    f_5m: dict[str, Any] | None,
    m_ctx_5m: dict[str, Any] | None,
    rv_1h: float | None,
    rv_1d: float | None,
    close_price: float,
) -> dict[str, float | None]:
    kc_u = f_5m.get("kc_upper") if f_5m else None
    kc_l = f_5m.get("kc_lower") if f_5m else None
    kc_pos: float | None = None
    if kc_u is not None and kc_l is not None and float(kc_u) > float(kc_l):
        kc_pos = (close_price - float(kc_l)) / (float(kc_u) - float(kc_l))

    reg = (m_ctx_5m or {}).get("volatility_regime")
    return {
        "atr_pct_5m": float(f_5m["atr_pct"]) if (f_5m and f_5m.get("atr_pct") is not None) else None,
        "bb_bandwidth_5m": float(f_5m["bb_bandwidth"]) if (f_5m and f_5m.get("bb_bandwidth") is not None) else None,
        "bb_pct_b_5m": float(f_5m["bb_pct_b"]) if (f_5m and f_5m.get("bb_pct_b") is not None) else None,
        "kc_position_5m": kc_pos,
        "hv_20_5m": float(f_5m["hv_20"]) if (f_5m and f_5m.get("hv_20") is not None) else None,
        "vix_close": float(m_ctx_5m["vix_value"]) if (m_ctx_5m and m_ctx_5m.get("vix_value") is not None) else None,
        "vix_intraday_change_pct": float(m_ctx_5m["vix_trend"]) if (m_ctx_5m and isinstance(m_ctx_5m.get("vix_trend"), (int, float))) else None,
        "rv_5m": float(m_ctx_5m["realized_volatility"]) if (m_ctx_5m and m_ctx_5m.get("realized_volatility") is not None) else None,
        "rv_1h": float(rv_1h) if rv_1h is not None else None,
        "rv_1d": float(rv_1d) if rv_1d is not None else None,
        "vol_regime_num": _REGIME_MAP.get(reg) if reg else None,
    }
