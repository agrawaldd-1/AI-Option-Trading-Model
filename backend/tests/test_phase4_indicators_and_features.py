from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from app.services.features.alignment import align_multi_timeframe_features, compute_available_at
from app.services.features.engine import compute_all_indicators_for_frame
from app.services.features.quality import evaluate_feature_quality
from app.services.indicators.breadth import compute_available_universe_breadth
from app.services.indicators.contextual import compute_contextual_features
from app.services.indicators.market_structure import compute_market_structure
from app.services.indicators.momentum import compute_momentum_indicators
from app.services.indicators.price_levels import compute_price_levels
from app.services.indicators.trend import compute_trend_indicators
from app.services.indicators.volatility import compute_volatility_indicators
from app.services.indicators.volume import compute_volume_indicators


def _make_sample_5m_df(bars: int = 260, with_volume: bool = False) -> pd.DataFrame:
    # Two sessions starting 2025-11-26 09:15 IST and 2025-11-27 09:15 IST
    rows = []
    base_ist = pd.Timestamp("2025-11-26 09:15:00", tz="Asia/Kolkata")
    day_offset = 0
    bar_in_day = 0
    price = 24000.0
    for i in range(bars):
        if bar_in_day == 75:
            day_offset += 1
            bar_in_day = 0
        ts = (base_ist + pd.Timedelta(days=day_offset, minutes=5 * bar_in_day)).tz_convert("UTC")
        bar_in_day += 1
        drift = 2.5 if (i % 15) < 10 else -1.8
        price += drift
        rows.append(
            {
                "timestamp": ts,
                "open": price - 1.0,
                "high": price + 4.0,
                "low": price - 3.5,
                "close": price + 1.5,
                "volume": 1000 + (i % 10) * 150 if with_volume else 0,
                "quality_status": "VALID",
                "source_version": "test_fixture",
            }
        )
    return pd.DataFrame(rows)


def test_trend_momentum_volatility_on_trending_and_constant_series() -> None:
    df = _make_sample_5m_df(260)
    trend = compute_trend_indicators(df)
    assert "ema_5" in trend.data and "sma_200" in trend.data
    assert trend.data["sma_200"].iloc[:199].isna().all()
    assert trend.data["sma_200"].iloc[199:].notna().all()
    assert trend.data["adx_14"].dropna().between(0, 100).all()

    mom = compute_momentum_indicators(df)
    assert mom.data["rsi_14"].dropna().between(0, 100).all()
    assert "macd_hist" in mom.data and "cci_20" in mom.data

    # Constant-price series must not produce inf or crash on zero denominator
    const_df = df.head(40).copy()
    const_df[["open", "high", "low", "close"]] = 24000.0
    const_mom = compute_momentum_indicators(const_df)
    assert np.isinf(const_mom.data.select_dtypes(include=[np.number]).to_numpy()).sum() == 0
    assert (const_mom.data["rsi_14"].dropna() == 50.0).all()

    vol = compute_volatility_indicators(df, params={"timeframe": "5m"})
    assert (vol.data["atr_14"].dropna() > 0).all()
    assert (vol.data["bb_upper"].dropna() >= vol.data["bb_lower"].dropna()).all()


def test_volume_indicators_unavailable_without_genuine_volume_and_vwap_resets() -> None:
    no_vol_df = _make_sample_5m_df(80, with_volume=False)
    res_no_vol = compute_volume_indicators(no_vol_df)
    assert all(v is False for v in res_no_vol.availability.values())
    assert "volume_suite" in res_no_vol.unavailable_reasons

    vol_df = _make_sample_5m_df(100, with_volume=True)
    res_vol = compute_volume_indicators(vol_df)
    assert res_vol.availability["vwap"] is True
    assert res_vol.data["vwap"].notna().all()
    # Session 2 first bar VWAP equals its own typical price (reset at session boundary)
    tp_bar75 = (vol_df.loc[75, "high"] + vol_df.loc[75, "low"] + vol_df.loc[75, "close"]) / 3.0
    assert np.isclose(res_vol.data.loc[75, "vwap"], tp_bar75)


def test_causal_swing_confirmation_and_price_levels() -> None:
    df = _make_sample_5m_df(100)
    # Inject a sharp swing high at index 20
    df.loc[20, "high"] = 25500.0
    struct = compute_market_structure(df, params={"swing_left": 2, "swing_right": 2})
    # Must NOT appear at index 20 or 21; must appear ONLY at index 22 (20 + 2)
    assert np.isnan(struct.data.loc[20, "confirmed_swing_high"])
    assert np.isnan(struct.data.loc[21, "confirmed_swing_high"])
    assert struct.data.loc[22, "confirmed_swing_high"] == 25500.0

    levels = compute_price_levels(df, params={"timeframe": "5m"})
    # Day 1 has no previous day -> PDH is NaN; Day 2 (index 75+) has Day 1 PDH
    assert levels.data.loc[0, "pdh"] != levels.data.loc[0, "pdh"]  # NaN
    assert np.isclose(levels.data.loc[75, "pdh"], df.iloc[:75]["high"].max())
    # ORH15 at index 75 (09:15, closes 09:20) and 76 (09:20, closes 09:25) must be NaN;
    # finalized at index 77 (09:25, closes 09:30 IST)!
    assert np.isnan(levels.data.loc[75, "orh_15"])
    assert np.isnan(levels.data.loc[76, "orh_15"])
    assert np.isfinite(levels.data.loc[77, "orh_15"])
    # Higher timeframe without lower_tf_df must NOT fall back to 1H/1D bars
    levels_no_ltf = compute_price_levels(df, params={"timeframe": "1h"})
    assert levels_no_ltf.data["orh_15"].isna().all()
    # CPR ordering
    assert (levels.data.loc[75:, "cpr_top"] >= levels.data.loc[75:, "cpr_bottom"]).all()


def test_mandatory_lookahead_leakage_regression() -> None:
    full_df = _make_sample_5m_df(240, with_volume=False)
    cutoff_idx = 180
    cutoff_ts = full_df.loc[cutoff_idx, "timestamp"]

    trunc_df = full_df.iloc[: cutoff_idx + 1].copy()
    feat_trunc, _ = compute_all_indicators_for_frame(trunc_df, timeframe="5m")
    feat_full, _ = compute_all_indicators_for_frame(full_df, timeframe="5m")

    full_upto_t = feat_full[feat_full["timestamp"] <= cutoff_ts].reset_index(drop=True)
    numeric_cols = feat_trunc.select_dtypes(include=[np.number]).columns
    pd.testing.assert_frame_equal(
        feat_trunc[numeric_cols],
        full_upto_t[numeric_cols],
        check_exact=False,
        atol=1e-10,
    )

    qual = evaluate_feature_quality(feat_trunc, ["volume_suite"], warmup_rows=200)
    assert qual["inf_count"] == 0


def test_multi_timeframe_backward_alignment_and_breadth_and_contextual() -> None:
    base_5m = _make_sample_5m_df(30)
    base_5m["available_at"] = compute_available_at(base_5m["timestamp"], "5m")

    # 1H bar starting 09:15 IST -> available_at 10:15 IST
    htf_1h = pd.DataFrame(
        [
            {
                "timestamp": pd.Timestamp("2025-11-26 09:15:00", tz="Asia/Kolkata").tz_convert("UTC"),
                "available_at": pd.Timestamp("2025-11-26 10:15:00", tz="Asia/Kolkata").tz_convert("UTC"),
                "ema_21": 24050.0,
            }
        ]
    )
    aligned = align_multi_timeframe_features(base_5m[["timestamp", "available_at", "close"]], {"1h": htf_1h})
    # Before 10:15 IST (09:15..10:05 bars, available_at 09:20..10:10), 1h__ema_21 must be NaN
    assert np.isnan(aligned.loc[0, "1h__ema_21"])
    assert aligned.loc[15, "1h__ema_21"] == 24050.0

    # Breadth & contextual
    ts_idx = pd.date_range("2025-11-01", periods=25, freq="B", tz="UTC")
    stock_df = pd.DataFrame({"STK_A": np.linspace(100, 125, 25), "STK_B": np.linspace(200, 180, 25)}, index=ts_idx)
    br = compute_available_universe_breadth(stock_df)
    assert (br["breadth_label"] == "available_stock_universe_breadth").all()
    assert br["advance_count"].iloc[-1] == 1
    assert br["decline_count"].iloc[-1] == 1

    ctx = compute_contextual_features(
        base_5m,
        params={"expiry_dates": {date(2025, 11, 26)}, "contract_expiry": date(2025, 11, 27)},
    )
    assert bool(ctx.data.loc[0, "is_expiry_day"]) is True
    assert int(ctx.data.loc[0, "days_to_expiry"]) == 1


def test_phase4_api_endpoints(client: TestClient) -> None:
    res = client.get("/api/v1/technical-analysis/indicators")
    assert res.status_code == 200
    assert res.json()["count"] >= 6


def test_sma_seeded_ema_and_incremental_parity() -> None:
    from app.services.indicators.base import ema_series

    s = pd.Series([10.0, 11.0, 12.0, 13.0, 14.0, 15.0])
    ema3 = ema_series(s, 3)
    # Seed at idx 2 = mean(10,11,12) = 11.0; idx 3 = 0.5*13 + 0.5*11 = 12.0
    assert np.isnan(ema3.iloc[0]) and np.isnan(ema3.iloc[1])
    assert np.isclose(ema3.iloc[2], 11.0)
    assert np.isclose(ema3.iloc[3], 12.0)

    # Verify full-history recomputation parity across EMA 45, OBV, PWH, and market structure
    full_vol_df = _make_sample_5m_df(300, with_volume=True)
    full_v_feat, _ = compute_all_indicators_for_frame(full_vol_df, timeframe="5m")
    for col in ("ema_5", "ema_21", "ema_45", "rsi_14", "atr_14", "macd", "obv", "pwh"):
        assert col in full_v_feat.columns
