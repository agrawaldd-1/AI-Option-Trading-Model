from datetime import datetime, timedelta, timezone

from app.services.ml.configuration import load_ml_config
from app.services.ml.datasets.leakage import audit_ml_leakage
from app.services.ml.features.patterns import extract_pattern_features
from app.services.ml.features.structure import extract_structure_features
from app.services.ml.features.volatility import extract_volatility_features
from app.services.patterns.geometry import IST


def test_chart_pattern_retest_leakage_blocked_before_retest_confirmed_at() -> None:
    t_1000 = datetime(2025, 3, 10, 10, 0, tzinfo=IST).astimezone(timezone.utc)
    t_1005 = datetime(2025, 3, 10, 10, 5, tzinfo=IST).astimezone(timezone.utc)
    t_1030 = datetime(2025, 3, 10, 10, 30, tzinfo=IST).astimezone(timezone.utc)

    # Even if terminal retest_status were set to RETEST_CONFIRMED, causal retest_confirmed_at=10:30 must NOT leak at 10:05
    cp = {
        "confirmed_at": t_1000,
        "breakout_direction": "BULLISH",
        "retest_status": "RETEST_CONFIRMED",
        "retest_confirmed_at": t_1030,
        "geometry_score": 0.85,
        "invalidation_level": 23900.0,
    }
    feats_1005 = extract_pattern_features([], [cp], t_1005, 24000.0)
    assert feats_1005["cp_retest_confirmed_count"] == 0.0

    feats_1030 = extract_pattern_features([], [cp], t_1030, 24000.0)
    assert feats_1030["cp_retest_confirmed_count"] == 1.0


def test_numeric_bos_choch_and_numeric_vix_pct_change() -> None:
    s_feats = extract_structure_features(
        {"structure_state": "BULLISH", "last_swing_high": 24100.0, "last_swing_low": 23900.0, "premium_discount_zone": "DISCOUNT"},
        "BULLISH",
        "BULLISH",
        "BULLISH",
        {"bos_event": 1, "choch_event": -1},
        24000.0,
    )
    assert s_feats["active_bos_bull"] == 1.0
    assert s_feats["active_bos_bear"] == 0.0
    assert s_feats["active_choch_bull"] == 0.0
    assert s_feats["active_choch_bear"] == 1.0

    v_feats = extract_volatility_features(
        {"atr_pct": 0.002, "bb_bandwidth": 0.01, "bb_pct_b": 0.6, "hv_20": 0.12},
        {"vix_value": 14.5, "vix_trend": "FALLING", "realized_volatility": 0.11, "volatility_regime": "NORMAL_VOLATILITY"},
        -2.35,
        0.10,
        0.12,
        24000.0,
    )
    assert v_feats["vix_intraday_change_pct"] == -2.35


def test_empty_splits_fail_leakage_audit_and_config_is_v101() -> None:
    cfg = load_ml_config()
    assert cfg.version == "1.1.0"
    assert cfg.dataset_version == "dataset_v1.1.0"

    empty_res = audit_ml_leakage(splits={}, feature_cols=["ret_1_5m"])
    assert empty_res["leakage_status"] == "FAILED"
    assert len(empty_res["missing_or_empty_splits"]) == 4
