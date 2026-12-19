import math
from typing import Sequence

from app.services.patterns.geometry import IST, TIMEFRAME_SECONDS, CandleBar
from app.services.volatility.configuration import VolatilityConfig
from app.services.volatility.schemas import RealizedVolatilityResult
from app.services.volatility.volatility_percentiles import rolling_percentile_rank, rolling_zscore


def compute_session_aware_log_returns(bars: Sequence[CandleBar], timeframe: str) -> list[float | None]:
    """
    Compute causal log returns ln(close_t / close_t-1).
    For intraday timeframes, excludes overnight gaps and irregular-duration gaps
    so irregular observations are never annualized as uniform-duration bars.
    """
    if not bars:
        return []
    rets: list[float | None] = [None]
    exp_sec = TIMEFRAME_SECONDS.get(timeframe)
    for p, c in zip(bars, bars[1:]):
        if p.close <= 0 or c.close <= 0 or not (math.isfinite(p.close) and math.isfinite(c.close)):
            rets.append(None)
            continue
        if timeframe != "1d":
            p_date = p.timestamp.astimezone(IST).date()
            c_date = c.timestamp.astimezone(IST).date()
            if p_date != c_date:
                rets.append(None)
                continue
            dt_sec = (c.timestamp - p.timestamp).total_seconds()
            if exp_sec and dt_sec != exp_sec:
                rets.append(None)
                continue
            # Exclude partial 15:15-15:30 1h bar from uniform-duration return annualization
            if timeframe == "1h" and (c.candle_close_time - c.timestamp).total_seconds() != 3600:
                rets.append(None)
                continue
        rets.append(math.log(c.close / p.close))
    return rets


def compute_annualized_hv(log_returns: Sequence[float | None], window: int, periods_per_year: float) -> tuple[float | None, float | None]:
    """
    Compute (rolling_variance, annualized_hv) from the trailing `window` valid same-session
    uniform-duration log returns (skipping legitimate overnight/partial-bar boundaries without bridging gaps).
    """
    valid = [float(r) for r in log_returns if r is not None and math.isfinite(r)]
    if len(valid) < window:
        return None, None
    vals = valid[-window:]
    mean = sum(vals) / window
    var = sum((v - mean) ** 2 for v in vals) / max(1, window - 1)
    hv = math.sqrt(max(0.0, var) * periods_per_year)
    return round(var, 8), round(hv, 6)


def analyze_realized_volatility(
    *,
    log_returns: Sequence[float | None],
    rv_history: Sequence[float],
    close_price: float,
    timeframe: str,
    config: VolatilityConfig,
    atr_14: float | None = None,
    bb_bandwidth: float | None = None,
) -> RealizedVolatilityResult:
    """Compute multi-window realized volatility, percentiles, Z-score, and expansion/contraction."""
    bars_per_day = config.annualization.intraday_bars_per_day.get(timeframe, 1.0)
    # Uniform intra-session return count per day: for 1h (6 full bars + 1 partial 15m), 5 uniform 1h returns/day
    if timeframe == "1d":
        returns_per_day = 1.0
    elif timeframe == "1h":
        returns_per_day = max(1.0, bars_per_day - 2.0)
    else:
        returns_per_day = max(1.0, bars_per_day - 1.0)
    periods_per_year = config.annualization.trading_days_per_year * returns_per_day

    rv_by_window: dict[str, float | None] = {}
    primary_var: float | None = None
    for w in config.windows.rv_windows:
        var, hv = compute_annualized_hv(log_returns, w, periods_per_year)
        rv_by_window[str(w)] = hv
        if w == config.windows.primary_rv_window:
            primary_var = var

    primary_rv = rv_by_window.get(str(config.windows.primary_rv_window))
    is_warmup = primary_rv is None

    atr_pct: float | None = None
    if atr_14 is not None and math.isfinite(atr_14) and close_price > 0:
        atr_pct = round(atr_14 / close_price, 6)

    rv_pct: float | None = None
    rv_z: float | None = None
    if primary_rv is not None:
        rv_pct = rolling_percentile_rank(
            rv_history, primary_rv, config.windows.percentile_lookback, config.windows.min_warmup_observations
        )
        _, rv_z = rolling_zscore(rv_history, primary_rv, config.windows.primary_rv_window, min_obs=5)

    short_rv = rv_by_window.get(str(min(config.windows.rv_windows)))
    exp_ratio: float | None = None
    is_exp: bool | None = None
    if short_rv is not None and primary_rv is not None and primary_rv > 1e-9:
        exp_ratio = round(short_rv / primary_rv, 6)
        is_exp = exp_ratio >= config.regime_thresholds.expansion_ratio_threshold

    curr_ret = log_returns[-1] if log_returns else None
    return RealizedVolatilityResult(
        log_return=round(curr_ret, 6) if (curr_ret is not None and math.isfinite(curr_ret)) else None,
        rv_by_window=rv_by_window,
        primary_rv=primary_rv,
        atr_14=round(atr_14, 4) if (atr_14 is not None and math.isfinite(atr_14)) else None,
        atr_pct=atr_pct,
        bollinger_bandwidth=round(bb_bandwidth, 6) if (bb_bandwidth is not None and math.isfinite(bb_bandwidth)) else None,
        rolling_variance=primary_var,
        rv_percentile=rv_pct,
        rv_zscore=rv_z,
        expansion_ratio=exp_ratio,
        is_expanding=is_exp,
        is_warmup=is_warmup,
    )
