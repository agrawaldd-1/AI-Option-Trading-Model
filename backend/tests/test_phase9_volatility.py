import math
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.services.patterns.geometry import CandleBar
from app.services.volatility.configuration import load_volatility_config
from app.services.volatility.engine import compute_volatility_series
from app.services.volatility.implied_volatility import compute_iv_percentile_and_rank
from app.services.volatility.iv_rv_comparison import compare_iv_and_rv
from app.services.volatility.realized_volatility import compute_annualized_hv, compute_session_aware_log_returns
from app.services.volatility.volatility_percentiles import rolling_percentile_rank, rolling_zscore

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _b1d(idx: int, close: float) -> CandleBar:
    ts = datetime(2025, 1, 1, 10, 0, tzinfo=UTC) + timedelta(days=idx)
    return CandleBar(timestamp=ts, candle_close_time=ts, open=close, high=close + 5, low=close - 5, close=close)


def test_realized_volatility_annualization_constant_window_and_percentiles() -> None:
    cfg = load_volatility_config()
    closes = [100.0 * math.exp(0.01 * ((-1) ** i) * (i % 3 + 1)) for i in range(30)]
    bars = [_b1d(i, c) for i, c in enumerate(closes)]
    rets = compute_session_aware_log_returns(bars, "1d")
    assert rets[0] is None
    assert abs(rets[1] - math.log(closes[1] / closes[0])) < 1e-9

    var, hv = compute_annualized_hv(rets, window=20, periods_per_year=252.0)
    assert var is not None and hv is not None and hv > 0

    # Constant-value window -> std=0.0, zscore=None (no division by zero)
    std_const, z_const = rolling_zscore([15.0] * 20, 15.0, window=20, min_obs=5)
    assert std_const == 0.0 and z_const is None

    # Insufficient warmup -> percentile=None
    assert rolling_percentile_rank([10.0, 12.0], 11.0, lookback=252, min_obs=20) is None
    assert rolling_percentile_rank([float(i) for i in range(30)], 25.0, lookback=252, min_obs=20) is not None


def test_iv_percentile_rank_and_iv_rv_comparison() -> None:
    cfg = load_volatility_config()
    hist = [0.10 + 0.01 * i for i in range(25)]  # 0.10 .. 0.34
    pct, rank = compute_iv_percentile_and_rank(hist, 0.22, lookback=252, min_obs=20)
    assert pct is not None and rank is not None
    assert abs(rank - 50.0) < 1e-6

    # Constant IV range -> rank=None
    _, rank_const = compute_iv_percentile_and_rank([0.15] * 25, 0.15, lookback=252, min_obs=20)
    assert rank_const is None

    diff, ratio, cls = compare_iv_and_rv(0.20, 0.10, cfg.iv_rv)
    assert diff == 0.10 and ratio == 2.0 and cls == "IV_RELATIVELY_HIGH"
    assert compare_iv_and_rv(None, 0.10, cfg.iv_rv) == (None, None, "UNAVAILABLE")


def test_volatility_series_prefix_parity_and_causal_regime() -> None:
    cfg = load_volatility_config()
    nifty = [_b1d(i, 24000.0 + (i % 5) * 40.0) for i in range(45)]
    vix = [_b1d(i, 13.0 + (i % 4) * 0.5) for i in range(45)]

    full_snaps, _ = compute_volatility_series(nifty_bars=nifty, vix_bars=vix, timeframe="1d", config=cfg)
    pref_snaps, _ = compute_volatility_series(nifty_bars=nifty[:30], vix_bars=vix[:30], timeframe="1d", config=cfg)

    assert len(full_snaps) == 45 and len(pref_snaps) == 30
    assert full_snaps[29]["realized_volatility"] == pref_snaps[29]["realized_volatility"]
    assert full_snaps[29]["volatility_regime"] == pref_snaps[29]["volatility_regime"]
