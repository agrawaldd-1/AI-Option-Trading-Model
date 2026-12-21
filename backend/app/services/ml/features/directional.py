from typing import Any

from app.services.patterns.geometry import IST, CandleBar


def _f(d: dict[str, Any] | None, k: str) -> float | None:
    if not d or d.get(k) is None:
        return None
    try:
        return float(d[k])
    except (TypeError, ValueError):
        return None


def extract_directional_price_features(
    *,
    bars: list[CandleBar],
    idx: int,
    f_5m: dict[str, Any] | None,
    tech_feats: dict[str, float | None],
    price_feats: dict[str, float | None],
    vix_pct_change_5m: float | None,
) -> dict[str, float | None]:
    """
    Non-duplicate causal directional price features (zero overlap with existing 99 baseline features).
    """
    b = bars[idx]
    c = b.close
    atr_pct = _f(f_5m, "atr_pct")

    def _atr_norm(ret_val: float | None) -> float | None:
        if ret_val is None or atr_pct is None or atr_pct <= 0:
            return None
        return ret_val / atr_pct

    e5_s = _f(f_5m, "ema_5_slope")
    e21_s = _f(f_5m, "ema_21_slope")
    trend_slope_5_21 = ((e5_s - e21_s) / c) if (e5_s is not None and e21_s is not None and c > 0) else None

    # Return persistence & 3-bar body pressure over completed same-session bars
    d_ist = b.timestamp.astimezone(IST).date()
    pos_cnt = 0
    valid_cnt = 0
    for k in range(6):
        j = idx - k
        if j <= 0:
            break
        cur_b, prev_b = bars[j], bars[j - 1]
        if prev_b.timestamp.astimezone(IST).date() != d_ist:
            break
        if (cur_b.timestamp - prev_b.timestamp).total_seconds() != 300:
            break
        valid_cnt += 1
        if cur_b.close > prev_b.close:
            pos_cnt += 1
    ret_persist_6 = ((pos_cnt / valid_cnt) - 0.5) if valid_cnt == 6 else None

    body_sum = 0.0
    body_cnt = 0
    for k in range(3):
        j = idx - k
        if j < 0:
            break
        bj = bars[j]
        if bj.timestamp.astimezone(IST).date() != d_ist:
            break
        if k > 0 and (bars[j + 1].timestamp - bj.timestamp).total_seconds() != 300:
            break
        rng = bj.high - bj.low
        body_sum += ((bj.close - bj.open) / rng) if rng > 0 else 0.0
        body_cnt += 1
    body_pressure_3 = (body_sum / body_cnt) if body_cnt == 3 else None

    r1 = price_feats.get("ret_1_5m")
    vix_div = (
        (1.0 if (r1 > 0 and vix_pct_change_5m > 0) or (r1 < 0 and vix_pct_change_5m < 0) else (-1.0 if (r1 != 0 and vix_pct_change_5m != 0) else 0.0))
        if (r1 is not None and vix_pct_change_5m is not None)
        else None
    )

    mtf_vals = [
        tech_feats.get("supertrend_direction"),
        tech_feats.get("ema_ribbon_alignment_num"),
        tech_feats.get("htf_15m_supertrend"),
        tech_feats.get("htf_15m_ema_ribbon"),
        tech_feats.get("htf_1h_supertrend"),
        tech_feats.get("htf_1h_ema_ribbon"),
        tech_feats.get("htf_1d_supertrend"),
        tech_feats.get("htf_1d_ema_ribbon"),
    ]
    valid_mtf = [v for v in mtf_vals if v is not None]
    mtf_score = (sum(valid_mtf) / len(valid_mtf)) if len(valid_mtf) == 8 else None

    return {
        "dir_atr_norm_ret_1_5m": _atr_norm(price_feats.get("ret_1_5m")),
        "dir_atr_norm_ret_3_5m": _atr_norm(price_feats.get("ret_3_5m")),
        "dir_atr_norm_ret_6_5m": _atr_norm(price_feats.get("ret_6_5m")),
        "dir_trend_slope_5_21": trend_slope_5_21,
        "dir_return_persistence_6": ret_persist_6,
        "dir_body_pressure_3": body_pressure_3,
        "dir_vix_nifty_divergence_5m": vix_div,
        "dir_mtf_agreement_score": mtf_score,
    }
