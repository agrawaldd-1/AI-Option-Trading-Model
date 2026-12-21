from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

import pytest

from app.services.ml.configuration import load_ml_config
from app.services.ml.datasets.quality import (
    audit_ml_dataset_quality,
    compute_split_stability_report,
    compute_train_redundancy_report,
)
from app.services.ml.feature_registry import build_feature_registry
from app.services.ml.features.breadth import precompute_universe_breadth_matrix
from app.services.ml.features.directional import extract_directional_price_features
from app.services.ml.features.price import extract_price_features
from app.services.ml.features.sector import precompute_sector_participation_matrix
from app.services.ml.point_in_time import build_regular_5m_close_matrix
from app.services.patterns.geometry import CandleBar


def test_ml_config_v111_and_feature_registry_counts() -> None:
    cfg = load_ml_config()
    assert cfg.dataset_version == "dataset_v1.1.1"
    assert cfg.feature_schema_version == "1.1.1"
    assert cfg.research_profiles["SPOT_RESEARCH_BASELINE"].enabled is True
    assert cfg.research_profiles["SPOT_DIRECTIONAL_ENRICHED_RESEARCH"].enabled is True
    assert cfg.research_profiles["SPOT_DIRECTIONAL_ENRICHED_RESEARCH"].require_directional_enrichment is True
    assert cfg.research_profiles["DERIVATIVES_DIRECTIONAL_ENRICHED_RESEARCH"].enabled is True
    assert cfg.research_profiles["LIVE_ENRICHED_RESEARCH"].enabled is False

    base_reg = build_feature_registry(include_derivatives=False, include_directional=False, schema_version="1.1.1")
    spot_dir_reg = build_feature_registry(include_derivatives=False, include_directional=True, schema_version="1.1.1")
    deriv_dir_reg = build_feature_registry(include_derivatives=True, include_directional=True, schema_version="1.1.1")

    assert len(base_reg) == 99
    assert len(spot_dir_reg) == 148
    assert len(deriv_dir_reg) == 157
    assert len({f.feature_name for f in deriv_dir_reg}) == 157


def test_universe_breadth_causality_and_missing_stock_handling() -> None:
    # Session 1: 4 bars (09:20..09:35 IST -> UTC 03:50..04:05), Session 2: 2 bars next day
    t0 = datetime(2026, 1, 5, 3, 50, tzinfo=timezone.utc)
    t_next = datetime(2026, 1, 6, 3, 50, tzinfo=timezone.utc)
    idx = pd.DatetimeIndex([t0 + timedelta(minutes=5 * i) for i in range(4)] + [t_next, t_next + timedelta(minutes=5)])

    stocks = pd.DataFrame(
        {
            "S1": [100.0, 101.0, 102.0, 103.0, 110.0, 111.0],
            "S2": [200.0, 199.0, 201.0, 202.0, 205.0, 204.0],
            "S3": [300.0, 302.0, np.nan, 303.0, 310.0, 312.0],
            "S4": [400.0, 401.0, 402.0, 403.0, 410.0, 411.0],
        },
        index=idx,
    )
    nifty = pd.Series([24000.0, 24020.0, 24040.0, 24060.0, 24200.0, 24220.0], index=idx)

    b1 = precompute_universe_breadth_matrix(stocks, nifty, total_universe_count=4)
    # Bar 0 (first bar) has no same-session prior return
    assert pd.isna(b1.iloc[0]["breadth_advance_count"])
    # Bar 2 has S3=NaN -> only 2 valid 5m returns (S3 missing at bar 2, so bar 2 has 3 valid: S1, S2, S4)
    assert b1.iloc[2]["breadth_unchanged_count"] == 0.0
    assert b1.iloc[2]["breadth_valid_coverage_ratio"] == 0.75
    # Session 2 bar 0 (idx 4) must NOT compute overnight return from idx 3
    assert pd.isna(b1.iloc[4]["breadth_advance_count"])

    # Strict causality: shock future bar (idx 3) and verify bars 0..2 are identical
    stocks_fut = stocks.copy()
    stocks_fut.iloc[3] = [999.0, 1.0, 999.0, 1.0]
    nifty_fut = nifty.copy()
    nifty_fut.iloc[3] = 20000.0
    b2 = precompute_universe_breadth_matrix(stocks_fut, nifty_fut, total_universe_count=4)
    pd.testing.assert_frame_equal(b1.iloc[:3], b2.iloc[:3])


def test_sector_participation_causality_and_relative_strength() -> None:
    t0 = datetime(2026, 1, 5, 3, 50, tzinfo=timezone.utc)
    idx = pd.DatetimeIndex([t0 + timedelta(minutes=5 * i) for i in range(6)])
    sec_df = pd.DataFrame(
        {
            "NSE:NIFTY_AUTO": [100.0, 101.0, 102.0, 103.0, 104.0, 105.0],
            "NSE:NIFTY_BANK": [200.0, 202.0, 204.0, 208.0, 210.0, 212.0],
            "NSE:NIFTY_FMCG": [300.0, 300.0, 299.0, 298.0, 297.0, 296.0],
            "NSE:NIFTY_IT": [400.0, 402.0, 404.0, 406.0, 408.0, 410.0],
            "NSE:NIFTY_METAL": [500.0, 501.0, 502.0, 503.0, 504.0, 505.0],
        },
        index=idx,
    )
    nifty = pd.Series([24000.0, 24024.0, 24048.0, 24072.0, 24096.0, 24120.0], index=idx)

    s1 = precompute_sector_participation_matrix(sec_df, nifty)
    assert np.isclose(
        s1.iloc[3]["sec_bank_rel_ret_15m"],
        (208.0 / 200.0 - 1.0) - (24072.0 / 24000.0 - 1.0),
    )
    assert s1.iloc[3]["sec_leader_laggard_spread_15m"] >= 0.0

    # Future shock at idx 5 does not alter idx 0..4
    sec_fut = sec_df.copy()
    sec_fut.iloc[5] = [1.0, 999.0, 1.0, 999.0, 1.0]
    s2 = precompute_sector_participation_matrix(sec_fut, nifty)
    pd.testing.assert_frame_equal(s1.iloc[:5], s2.iloc[:5])


def test_directional_price_features_causality_and_no_overlap() -> None:
    t0 = datetime(2026, 1, 5, 3, 45, tzinfo=timezone.utc)
    bars = [
        CandleBar(
            timestamp=t0 + timedelta(minutes=5 * i),
            candle_close_time=t0 + timedelta(minutes=5 * (i + 1)),
            open=24000.0 + i * 5.0,
            high=24008.0 + i * 5.0,
            low=23998.0 + i * 5.0,
            close=24005.0 + i * 5.0,
            volume=0,
            quality_status="VALID",
        )
        for i in range(8)
    ]
    f_5m = {"atr_pct": 0.001, "ema_5_slope": 2.0, "ema_21_slope": 1.0}
    tech_feats = {
        "supertrend_direction": 1.0,
        "ema_ribbon_alignment_num": 1.0,
        "htf_15m_supertrend": 1.0,
        "htf_15m_ema_ribbon": 1.0,
        "htf_1h_supertrend": 1.0,
        "htf_1h_ema_ribbon": 1.0,
        "htf_1d_supertrend": 1.0,
        "htf_1d_ema_ribbon": 1.0,
    }
    p_feats = extract_price_features(bars, 6, 24000.0, 24040.0, 23998.0, 0.0)
    d1 = extract_directional_price_features(
        bars=bars,
        idx=6,
        f_5m=f_5m,
        tech_feats=tech_feats,
        price_feats=p_feats,
        vix_pct_change_5m=-0.002,
    )
    assert len(d1) == 8
    assert d1["dir_return_persistence_6"] == 0.5
    assert d1["dir_mtf_agreement_score"] == 1.0
    assert d1["dir_vix_nifty_divergence_5m"] == -1.0

    # Mutate future bar 7 -> idx 6 must remain identical
    bars_mut = list(bars)
    bars_mut[7] = CandleBar(
        timestamp=bars[7].timestamp,
        candle_close_time=bars[7].candle_close_time,
        open=1000.0,
        high=1000.0,
        low=1000.0,
        close=1000.0,
        volume=0,
        quality_status="VALID",
    )
    d2 = extract_directional_price_features(
        bars=bars_mut,
        idx=6,
        f_5m=f_5m,
        tech_feats=tech_feats,
        price_feats=p_feats,
        vix_pct_change_5m=-0.002,
    )
    assert d1 == d2


def test_quality_audit_detects_high_correlation_and_stability() -> None:
    n = 30
    x = np.linspace(0.0, 1.0, n)
    df = pd.DataFrame(
        {
            "decision_timestamp": [datetime(2026, 1, 5, 3, 45, tzinfo=timezone.utc) + timedelta(minutes=5 * i) for i in range(n)],
            "f1": x,
            "f2": x * 2.0 + 0.001,
            "f3": np.concatenate([np.zeros(15), np.ones(15) * 5.0]),
            "movement_label": ["UP", "DOWN", "SIDEWAYS"] * 10,
        }
    )
    rep = audit_ml_dataset_quality(df=df, required_cols=["f1", "f2"], optional_cols=["f3"])
    assert rep["quality_status"] == "PASSED"
    assert "high_correlation_pairs" not in rep

    red = compute_train_redundancy_report(train_df=df.iloc[:15], feature_cols=["f1", "f2", "f3"])
    assert red["reference_split"] == "train"
    assert red["high_correlation_pair_count"] >= 1
    assert red["high_correlation_pairs"][0]["feature_a"] == "f1"
    assert red["high_correlation_pairs"][0]["feature_b"] == "f2"

    stab = compute_split_stability_report(
        splits={"train": df.iloc[:15], "validation": df.iloc[15:]},
        feature_cols=["f1", "f2", "f3"],
    )
    assert stab["comparisons"]["validation"]["shifted_feature_count_ge_0_5_std"] >= 1


def test_regular_session_filtering_and_deterministic_conflict_rejection() -> None:
    # 2024-03-02 is Saturday special session -> must be excluded
    # 2026-01-05 09:15 IST (03:45 UTC) is valid regular session
    ts_sat = datetime(2024, 3, 2, 3, 45, tzinfo=timezone.utc)
    ts_reg = datetime(2026, 1, 5, 3, 45, tzinfo=timezone.utc)
    ts_after = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)  # 15:30 IST open -> after 15:25

    mat, meta = build_regular_5m_close_matrix(
        [
            ("S1", ts_sat, 100.0, "src_a"),
            ("S1", ts_after, 101.0, "src_a"),
            ("S1", ts_reg, 102.0, "src_b"),
            ("S1", ts_reg, 102.0, "src_a"),  # identical duplicate -> deterministic resolution
        ]
    )
    assert meta["excluded_non_regular_candles"] == 2
    assert meta["duplicate_resolved_count"] == 1
    assert list(mat.columns) == ["S1"]
    assert len(mat) == 1
    assert mat.iloc[0]["S1"] == 102.0

    with pytest.raises(ValueError, match="Conflicting duplicate"):
        build_regular_5m_close_matrix(
            [
                ("S1", ts_reg, 102.0, "src_a"),
                ("S1", ts_reg, 105.0, "src_b"),
            ]
        )


def test_intermediate_missing_candle_blocks_15m_returns_and_body_pressure_gap() -> None:
    t0 = datetime(2026, 1, 5, 3, 50, tzinfo=timezone.utc)
    idx = pd.DatetimeIndex([t0 + timedelta(minutes=5 * i) for i in range(4)])
    # S1 has missing intermediate candle at bar 1 -> 15m return at bar 3 MUST be NaN
    sec_df = pd.DataFrame(
        {
            "NSE:NIFTY_AUTO": [100.0, np.nan, 102.0, 103.0],
            "NSE:NIFTY_BANK": [200.0, 201.0, 202.0, 203.0],
        },
        index=idx,
    )
    nifty = pd.Series([24000.0, 24010.0, 24020.0, 24030.0], index=idx)
    sec_res = precompute_sector_participation_matrix(sec_df, nifty)
    assert pd.isna(sec_res.iloc[3]["sec_auto_ret_15m"])
    assert pd.notna(sec_res.iloc[3]["sec_bank_ret_15m"])

    # Gap inside 3-bar directional body pressure window -> must return None
    bars_gap = [
        CandleBar(timestamp=t0, candle_close_time=t0 + timedelta(minutes=5), open=100.0, high=102.0, low=99.0, close=101.0, volume=0, quality_status="VALID"),
        CandleBar(timestamp=t0 + timedelta(minutes=10), candle_close_time=t0 + timedelta(minutes=15), open=101.0, high=103.0, low=100.0, close=102.0, volume=0, quality_status="VALID"),
        CandleBar(timestamp=t0 + timedelta(minutes=15), candle_close_time=t0 + timedelta(minutes=20), open=102.0, high=104.0, low=101.0, close=103.0, volume=0, quality_status="VALID"),
    ]
    d_gap = extract_directional_price_features(
        bars=bars_gap,
        idx=2,
        f_5m={"atr_pct": 0.001},
        tech_feats={},
        price_feats={"ret_1_5m": 0.01},
        vix_pct_change_5m=-0.01,
    )
    assert d_gap["dir_body_pressure_3"] is None
