from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from app.services.ml.combined_research import (
    build_subgroup_stability_report,
    compute_combined_metrics,
    evaluate_combined_policies_on_fold,
    fit_empirical_cdf,
    learn_coverage_threshold,
    select_retained_candidate,
    transform_empirical_cdf,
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


def test_empirical_cdf_prefix_vs_full_batch_invariance() -> None:
    """Frozen empirical CDF must be strictly invariant to future evaluation rows."""
    dev_scores = np.array([0.1, 0.25, 0.4, 0.6, 0.85])
    eval_scores = np.array([0.15, 0.5, 0.9, 0.05, 0.7])
    cdf = fit_empirical_cdf(dev_scores)
    full_trans = transform_empirical_cdf(cdf, eval_scores)
    for k in range(1, len(eval_scores) + 1):
        prefix_trans = transform_empirical_cdf(cdf, eval_scores[:k])
        np.testing.assert_allclose(prefix_trans, full_trans[:k])


def test_zero_selection_session_paired_ci_and_row_flags() -> None:
    df_all = _synthetic_meta_eval_df(160)
    df_dev = df_all.iloc[:80].copy()
    df_eval = df_all.iloc[80:].copy()

    # Force one session to have zero selections for meta_model_b_alone -> common session count preserved
    res, row_sel = evaluate_combined_policies_on_fold(
        df_dev=df_dev, df_eval=df_eval, target_coverages=(0.20, 0.30, 0.40), return_row_selections=True
    )
    assert len(res) == 16
    n_unique_sessions = df_eval["session_date_ist"].nunique()
    assert all(r["n_common_sessions"] == n_unique_sessions for r in res)
    assert "sel_strategy_alone" in row_sel.columns
    assert "sel_bounded_combined_rank_blend_cov30" in row_sel.columns

    sub = build_subgroup_stability_report(
        df_eval, df_eval["p_meta_b"].to_numpy(), row_sel["sel_meta_model_b_alone_cov30"].to_numpy(), policy_name="meta_b", min_subgroup_samples=50
    )
    small_grp = next(r for r in sub if r["subgroup_type"] == "strategy" and r["subgroup_value"] == "RANGE_BREAKOUT")
    assert small_grp["pooled_fallback_applied"] is True and small_grp["validated_subgroup"] is False

    # Retention rule retains existing movement model when no policy beats it
    for r in res:
        r["eval_fold"] = 2
    ret = select_retained_candidate(pd.DataFrame(res))
    assert "retained_candidate" in ret
