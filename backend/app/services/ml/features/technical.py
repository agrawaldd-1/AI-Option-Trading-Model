from typing import Any


def _bias_num(val: Any) -> float | None:
    if val == "BULLISH" or val == 1 or val == 1.0:
        return 1.0
    if val == "BEARISH" or val == -1 or val == -1.0:
        return -1.0
    if val in ("NEUTRAL", "MIXED", "COMPRESSED", "SIDEWAYS") or val == 0 or val == 0.0:
        return 0.0
    return None


def _f(d: dict[str, Any] | None, key: str) -> float | None:
    if not d:
        return None
    v = d.get(key)
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def extract_technical_features(
    f_5m: dict[str, Any] | None,
    f_15m: dict[str, Any] | None,
    f_1h: dict[str, Any] | None,
    f_1d: dict[str, Any] | None,
    close_price: float,
) -> dict[str, float | None]:
    r_15m = _bias_num(f_15m.get("ema_ribbon_alignment") if f_15m else None)
    st_15m = _bias_num(f_15m.get("supertrend_direction") if f_15m else None)
    r_1h = _bias_num(f_1h.get("ema_ribbon_alignment") if f_1h else None)
    st_1h = _bias_num(f_1h.get("supertrend_direction") if f_1h else None)
    r_1d = _bias_num(f_1d.get("ema_ribbon_alignment") if f_1d else None)
    st_1d = _bias_num(f_1d.get("supertrend_direction") if f_1d else None)
    htf_parts = [x for x in (r_1h, st_1h, r_1d, st_1d) if x is not None]
    htf_score = (sum(htf_parts) / len(htf_parts)) if len(htf_parts) == 4 else None

    cpr_top = _f(f_5m, "cpr_top")
    cpr_bot = _f(f_5m, "cpr_bottom")
    cpr_width_pct = ((cpr_top - cpr_bot) / close_price) if (cpr_top is not None and cpr_bot is not None and close_price > 0) else None

    def _dist(level_key: str) -> float | None:
        lv = _f(f_5m, level_key)
        return ((close_price - lv) / lv) if (lv is not None and lv > 0) else None

    return {
        "dist_ema_5_pct": _f(f_5m, "dist_ema_5_pct"),
        "dist_ema_21_pct": _f(f_5m, "dist_ema_21_pct"),
        "dist_sma_50_pct": _f(f_5m, "dist_sma_50_pct"),
        "dist_sma_200_pct": _f(f_5m, "dist_sma_200_pct"),
        "ema_ribbon_alignment_num": _bias_num(f_5m.get("ema_ribbon_alignment") if f_5m else None),
        "ema_ribbon_spread": _f(f_5m, "ema_ribbon_spread"),
        "adx_14": _f(f_5m, "adx_14"),
        "plus_di_14": _f(f_5m, "plus_di_14"),
        "minus_di_14": _f(f_5m, "minus_di_14"),
        "supertrend_direction": _bias_num(f_5m.get("supertrend_direction") if f_5m else None),
        "htf_15m_ema_ribbon": r_15m,
        "htf_15m_supertrend": st_15m,
        "htf_15m_rsi_14": _f(f_15m, "rsi_14"),
        "htf_15m_adx_14": _f(f_15m, "adx_14"),
        "htf_1h_ema_ribbon": r_1h,
        "htf_1h_supertrend": st_1h,
        "htf_1d_ema_ribbon": r_1d,
        "htf_1d_supertrend": st_1d,
        "htf_alignment_score": htf_score,
        "rsi_14": _f(f_5m, "rsi_14"),
        "rsi_slope": _f(f_5m, "rsi_slope"),
        "macd_hist": _f(f_5m, "macd_hist"),
        "stoch_rsi_k": _f(f_5m, "stoch_rsi_k"),
        "roc_5": _f(f_5m, "roc_5"),
        "roc_20": _f(f_5m, "roc_20"),
        "cci_20": _f(f_5m, "cci_20"),
        "williams_r_14": _f(f_5m, "williams_r_14"),
        "dist_pdh_pct": _f(f_5m, "dist_pdh_pct"),
        "dist_pdl_pct": _f(f_5m, "dist_pdl_pct"),
        "dist_pdc_pct": _f(f_5m, "dist_pdc_pct"),
        "dist_pivot_pct": _f(f_5m, "dist_pivot_pct"),
        "cpr_width_pct": cpr_width_pct,
        "dist_orh_15_pct": _dist("orh_15"),
        "dist_orl_15_pct": _dist("orl_15"),
        "dist_pwh_pct": _dist("pwh"),
        "dist_pwl_pct": _dist("pwl"),
        "dist_nearest_res_pct": _dist("nearest_resistance"),
        "dist_nearest_sup_pct": _dist("nearest_support"),
    }
