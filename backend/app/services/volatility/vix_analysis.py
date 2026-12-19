import math
from datetime import datetime
from typing import Sequence

from app.services.volatility.base import VixTrendState
from app.services.volatility.configuration import VolatilityConfig
from app.services.volatility.schemas import VixAnalysisResult
from app.services.volatility.volatility_percentiles import rolling_percentile_rank, rolling_zscore


def _pearson_corr(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) != len(ys) or len(xs) < 5:
        return None
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx <= 1e-12 or dy <= 1e-12:
        return None
    return round(num / (dx * dy), 6)


def analyze_vix_series(
    *,
    vix_closes: Sequence[float],
    vix_opens: Sequence[float],
    vix_available_at: datetime | None,
    previous_session_close: float | None,
    nifty_returns: Sequence[float],
    vix_returns: Sequence[float],
    as_of_ts: datetime,
    timeframe: str,
    config: VolatilityConfig,
    session_open_vix: float | None = None,
    aligned_return_pairs: Sequence[tuple[float, float]] | None = None,
) -> VixAnalysisResult:
    """Analyze India VIX using strictly completed, available candles."""
    if not vix_closes or vix_available_at is None:
        return VixAnalysisResult(trend_state="UNKNOWN", is_stale=True)

    curr = vix_closes[-1]
    if not math.isfinite(curr) or curr <= 0.0:
        return VixAnalysisResult(trend_state="UNKNOWN", is_stale=True)

    max_age = config.staleness.max_vix_age_seconds.get(timeframe, 7200)
    age_sec = (as_of_ts - vix_available_at).total_seconds()
    is_stale = age_sec < 0 or age_sec > max_age

    abs_chg: float | None = None
    pct_chg: float | None = None
    if previous_session_close is not None and math.isfinite(previous_session_close) and previous_session_close > 0:
        abs_chg = round(curr - previous_session_close, 6)
        pct_chg = round(abs_chg / previous_session_close, 6)

    intraday_ref = session_open_vix if session_open_vix is not None else (vix_opens[-1] if timeframe == "1d" and vix_opens else None)
    intraday_chg: float | None = None
    if intraday_ref is not None and math.isfinite(intraday_ref) and intraday_ref > 0:
        intraday_chg = round((curr - intraday_ref) / intraday_ref, 6)

    log_ret: float | None = None
    if len(vix_closes) >= 2 and vix_closes[-2] > 0:
        log_ret = round(math.log(curr / vix_closes[-2]), 6)

    w_short = config.windows.vix_ma_windows[0]
    w_long = config.windows.vix_ma_windows[-1]
    ma_short = round(sum(vix_closes[-w_short:]) / w_short, 6) if len(vix_closes) >= w_short else None
    ma_long = round(sum(vix_closes[-w_long:]) / w_long, 6) if len(vix_closes) >= w_long else None

    momentum: float | None = None
    if len(vix_closes) > w_short and vix_closes[-1 - w_short] > 0:
        momentum = round((curr - vix_closes[-1 - w_short]) / vix_closes[-1 - w_short], 6)

    acceleration: float | None = None
    if len(vix_closes) > w_short + 1 and vix_closes[-2] > 0 and vix_closes[-2 - w_short] > 0:
        prev_mom = (vix_closes[-2] - vix_closes[-2 - w_short]) / vix_closes[-2 - w_short]
        if momentum is not None:
            acceleration = round(momentum - prev_mom, 6)

    r_std, r_z = rolling_zscore(vix_closes[:-1], curr, config.windows.vix_zscore_window, min_obs=5)
    r_pct = rolling_percentile_rank(
        vix_closes[:-1], curr, config.windows.percentile_lookback, config.windows.min_warmup_observations
    )

    trend: VixTrendState = "UNKNOWN"
    trend_th = config.regime_thresholds.vix_trend_threshold
    if ma_short is not None and ma_long is not None and ma_long > 0:
        rel_diff = (ma_short - ma_long) / ma_long
        if rel_diff > trend_th:
            trend = "RISING"
        elif rel_diff < -trend_th:
            trend = "FALLING"
        else:
            trend = "STABLE"

    is_exp: bool | None = None
    if ma_long is not None and ma_long > 0:
        is_exp = curr > ma_long * config.regime_thresholds.vix_expansion_threshold

    corr_w = config.windows.correlation_window
    if aligned_return_pairs is not None:
        tail_pairs = aligned_return_pairs[-corr_w:]
        corr = _pearson_corr([p[0] for p in tail_pairs], [p[1] for p in tail_pairs]) if len(tail_pairs) >= corr_w else None
    else:
        corr = _pearson_corr(nifty_returns[-corr_w:], vix_returns[-corr_w:]) if len(nifty_returns) >= corr_w and len(vix_returns) >= corr_w else None

    return VixAnalysisResult(
        vix_value=round(curr, 4),
        previous_session_close=round(previous_session_close, 4) if previous_session_close is not None else None,
        abs_change=abs_chg,
        pct_change=pct_chg,
        intraday_change=intraday_chg,
        log_return=log_ret,
        ma_short=ma_short,
        ma_long=ma_long,
        momentum=momentum,
        acceleration=acceleration,
        rolling_std=r_std,
        rolling_zscore=r_z,
        rolling_percentile=r_pct,
        trend_state=trend,
        is_expanding=is_exp,
        nifty_vix_correlation=corr,
        vix_available_at=vix_available_at,
        is_stale=is_stale,
    )
