from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from app.services.ml.combined_research import (
    build_subgroup_stability_report,
    compute_combined_metrics,
    evaluate_combined_policies_on_fold,
    learn_coverage_threshold,
)


def _synthetic_meta_eval_df(n: int = 120) -> pd.DataFrame:
    t0 = datetime(2024, 6, 1, 3, 45, tzinfo=timezone.utc)
    rng = np.random.default_rng(42)
    rows = []
    for i in range(n):
        ts = t0 + timedelta(minutes=5 * i)
        mv = rng.uniform(0.1, 0.9)
        mb = np.clip(0.5 * mv + rng.uniform(0.0, 0.4), 0.01, 0.99)
        mc = np.clip(0.4 * mv + rng.uniform(0.0, 0.4), 0.01, 0.99)
        lbl = "CORRECT_DIRECTION" if (mv + mb) > 1.1 else ("WRONG_DIRECTION" if i % 5 == 0 else "NO_MOVEMENT")
        rows.append(
            {
                "decision_timestamp": ts,
                "session_date_ist": f"2024-06-{(1 + i // 20):02d}",
                "strategy_name": "CPR_PIVOT_REACTION" if i % 3 != 0 else "RANGE_BREAKOUT",
                "volatility_regime": "NORMAL_VOLATILITY",
                "daily_trend": "BULLISH",
                "decision": "BUY_CE" if i % 2 == 0 else "BUY_PE",
                "strat_session_period_num": float(i % 3),
                "meta_outcome_multiclass": lbl,
                "meta_success_binary": 1 if lbl == "CORRECT_DIRECTION" else 0,
                "direction_adjusted_forward_return": 0.002 if lbl == "CORRECT_DIRECTION" else (-0.001 if lbl == "WRONG_DIRECTION" else 0.0),
                "oof_p_move_binary": mv,
                "p_meta_b": mb,
                "p_meta_c": mc,
            }
        )
    return pd.DataFrame(rows)


def test_learn_coverage_threshold_and_non_prob_rank_blend_guard() -> None:
    scores = np.linspace(0.0, 1.0, 101)
    assert np.isclose(learn_coverage_threshold(scores, 0.20), 0.80)
    assert np.isclose(learn_coverage_threshold(scores, 0.30), 0.70)
    assert np.isclose(learn_coverage_threshold(scores, 0.40), 0.60)
    with pytest.raises(ValueError):
        learn_coverage_threshold(scores, 0.0)

    df = _synthetic_meta_eval_df(60)
    m_non_prob = compute_combined_metrics(df, df["oof_p_move_binary"].to_numpy(), np.ones(len(df), dtype=bool), is_comparable_prob=False)
    assert m_non_prob["brier_score"] is None
    assert m_non_prob["binary_log_loss"] is None
    assert m_non_prob["options_profitability_claimed"] is False

    m_prob = compute_combined_metrics(df, df["p_meta_b"].to_numpy(), np.ones(len(df), dtype=bool), is_comparable_prob=True)
    assert m_prob["brier_score"] is not None
    assert m_prob["binary_log_loss"] is not None
    assert m_prob["ece"] is not None


def test_subgroup_pooled_fallback_and_identical_timestamp_policies() -> None:
    df_all = _synthetic_meta_eval_df(160)
    df_dev = df_all.iloc[:80].copy()
    df_eval = df_all.iloc[80:].copy()

    sub = build_subgroup_stability_report(df_eval, df_eval["p_meta_b"].to_numpy(), np.ones(len(df_eval), dtype=bool), min_subgroup_samples=50)
    small_grp = next(r for r in sub if r["subgroup_type"] == "strategy" and r["subgroup_value"] == "RANGE_BREAKOUT")
    assert small_grp["pooled_fallback_applied"] is True

    res = evaluate_combined_policies_on_fold(df_dev=df_dev, df_eval=df_eval, target_coverages=(0.20, 0.30, 0.40))
    # 1 strategy_alone + 3 coverages * 5 policies = 16 rows
    assert len(res) == 16
    assert all(r["total_count"] == len(df_eval) for r in res)
    assert all(r["options_profitability_claimed"] is False for r in res)
    blend_rows = [r for r in res if r["policy"] == "bounded_combined_rank_blend"]
    assert all(r["brier_score"] is None and r["ece"] is None for r in blend_rows)
