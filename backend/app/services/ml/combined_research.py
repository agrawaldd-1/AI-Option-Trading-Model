from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    log_loss,
    precision_score,
    recall_score,
)


def compute_ece(y_true: np.ndarray, p: np.ndarray, n_bins: int = 10) -> float:
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece, n = 0.0, len(y_true)
    if n == 0:
        return 0.0
    for i in range(n_bins):
        lo, hi = bins[i], bins[i + 1]
        m = (p >= lo) & (p <= hi if i == n_bins - 1 else p < hi)
        if m.any():
            ece += (m.sum() / n) * abs(float(y_true[m].mean()) - float(p[m].mean()))
    return float(ece)


def fit_empirical_cdf(dev_scores: np.ndarray) -> np.ndarray:
    """Fit frozen sorted reference array strictly on earlier development scores."""
    arr = np.asarray(dev_scores, dtype=float)
    if arr.size == 0:
        raise ValueError("dev_scores must be non-empty.")
    return np.sort(arr)


def transform_empirical_cdf(sorted_ref: np.ndarray, scores: np.ndarray) -> np.ndarray:
    """Transform scores using frozen empirical CDF (prefix-invariant, zero batch leakage)."""
    arr = np.asarray(scores, dtype=float)
    return np.searchsorted(sorted_ref, arr, side="right").astype(float) / float(len(sorted_ref))


def learn_coverage_threshold(scores_dev: np.ndarray, target_coverage: float) -> float:
    """Learn threshold strictly from earlier development predictions to achieve target_coverage."""
    if not (0.0 < target_coverage <= 1.0):
        raise ValueError(f"target_coverage must be in (0, 1], got {target_coverage}")
    if len(scores_dev) == 0:
        raise ValueError("scores_dev must be non-empty.")
    if target_coverage >= 1.0:
        return float(np.min(scores_dev))
    return float(np.quantile(scores_dev, 1.0 - target_coverage))


def _paired_session_ci95(
    df_eval: pd.DataFrame,
    sel_a: np.ndarray,
    sel_b: np.ndarray | None = None,
) -> dict[str, float | int | None]:
    """
    Compute session-block 95% CI on per-eligible-opportunity direction-adjusted return
    across ALL common sessions (using 0.0 contribution for unselected opportunities,
    including sessions where a policy selects zero opportunities).
    """
    if "session_date_ist" not in df_eval.columns:
        return {
            "n_common_sessions": 0,
            "opp_ret_ci95_low": None,
            "opp_ret_ci95_high": None,
            "paired_opp_diff_ci95_low": None,
            "paired_opp_diff_ci95_high": None,
        }

    work = df_eval[["session_date_ist", "direction_adjusted_forward_return"]].copy()
    work["_opp_a"] = np.where(sel_a, work["direction_adjusted_forward_return"], 0.0)
    if sel_b is not None:
        work["_opp_b"] = np.where(sel_b, work["direction_adjusted_forward_return"], 0.0)

    sess_means_a: list[float] = []
    paired_diffs: list[float] = []
    for _, grp in work.groupby("session_date_ist"):
        ra = float(grp["_opp_a"].mean())
        sess_means_a.append(ra)
        if sel_b is not None:
            paired_diffs.append(ra - float(grp["_opp_b"].mean()))

    n_s = len(sess_means_a)
    if n_s > 1:
        m_r = float(np.mean(sess_means_a))
        se_r = float(np.std(sess_means_a, ddof=1) / np.sqrt(n_s))
        r_lo, r_hi = round(m_r - 1.96 * se_r, 6), round(m_r + 1.96 * se_r, 6)
    else:
        r_lo, r_hi = None, None

    if len(paired_diffs) > 1:
        m_d = float(np.mean(paired_diffs))
        se_d = float(np.std(paired_diffs, ddof=1) / np.sqrt(len(paired_diffs)))
        d_lo, d_hi = round(m_d - 1.96 * se_d, 6), round(m_d + 1.96 * se_d, 6)
    else:
        d_lo, d_hi = None, None

    return {
        "n_common_sessions": n_s,
        "opp_ret_ci95_low": r_lo,
        "opp_ret_ci95_high": r_hi,
        "paired_opp_diff_ci95_low": d_lo,
        "paired_opp_diff_ci95_high": d_hi,
    }


def compute_combined_metrics(
    df_eval: pd.DataFrame,
    scores: np.ndarray,
    selected_mask: np.ndarray,
    *,
    is_comparable_prob: bool = False,
    baseline_selected_mask: np.ndarray | None = None,
) -> dict[str, Any]:
    """Compute Phase 11D.3/11D.4 evaluation metrics without claiming options profitability."""
    y_bin = df_eval["meta_success_binary"].to_numpy()
    y_mc = df_eval["meta_outcome_multiclass"].to_numpy()
    y_pred = selected_mask.astype(int)

    mov_mask = y_mc != "NO_MOVEMENT"
    wrong_mask = y_mc == "WRONG_DIRECTION"
    side_mask = y_mc == "NO_MOVEMENT"

    cond_dir_acc = (
        float((y_mc[selected_mask & mov_mask] == "CORRECT_DIRECTION").mean())
        if (selected_mask & mov_mask).any()
        else None
    )
    wrong_rej = float((~selected_mask[wrong_mask]).mean()) if wrong_mask.any() else 0.0
    side_rej = float((~selected_mask[side_mask]).mean()) if side_mask.any() else 0.0

    dir_ap = float(average_precision_score(y_bin, scores)) if len(np.unique(y_bin)) > 1 else None
    selected_mean_ret = float(df_eval.loc[selected_mask, "direction_adjusted_forward_return"].mean()) if selected_mask.any() else 0.0
    per_opp_mean_ret = float(np.where(selected_mask, df_eval["direction_adjusted_forward_return"], 0.0).mean()) if len(df_eval) else 0.0

    prob_metrics: dict[str, float | None] = {"brier_score": None, "binary_log_loss": None, "ece": None}
    if is_comparable_prob:
        p_clip = np.clip(scores, 1e-7, 1.0 - 1e-7)
        prob_metrics = {
            "brier_score": round(float(brier_score_loss(y_bin, p_clip)), 4),
            "binary_log_loss": round(float(log_loss(y_bin, p_clip, labels=[0, 1])), 4),
            "ece": round(compute_ece(y_bin, p_clip), 4),
        }

    ci = _paired_session_ci95(df_eval, selected_mask, baseline_selected_mask)
    return {
        "selected_count": int(selected_mask.sum()),
        "total_count": int(len(df_eval)),
        "actual_coverage": round(float(selected_mask.mean()), 4),
        "correct_dir_precision": round(float(precision_score(y_bin, y_pred, zero_division=0)), 4),
        "correct_dir_recall": round(float(recall_score(y_bin, y_pred, zero_division=0)), 4),
        "conditional_dir_accuracy": round(cond_dir_acc, 4) if cond_dir_acc is not None else None,
        "wrong_dir_rejection_rate": round(wrong_rej, 4),
        "sideways_rejection_rate": round(side_rej, 4),
        "directional_ap": round(dir_ap, 4) if dir_ap is not None else None,
        **prob_metrics,
        "selected_signal_mean_dir_adj_return": round(selected_mean_ret, 6),
        "per_eligible_opp_dir_adj_return": round(per_opp_mean_ret, 6),
        **ci,
        "options_profitability_claimed": False,
    }


def build_subgroup_stability_report(
    df_eval: pd.DataFrame,
    scores: np.ndarray,
    selected_mask: np.ndarray,
    *,
    policy_name: str = "unknown",
    target_coverage: float | None = None,
    min_subgroup_samples: int = 100,
) -> list[dict[str, Any]]:
    """
    Analyze policy-specific performance by strategy, volatility regime, trend regime, direction,
    and session period. Flags small subgroups (n < min_subgroup_samples) as pooled_fallback_applied=True
    and validated=False.
    """
    rows: list[dict[str, Any]] = []
    work = df_eval.copy()
    work["_score"] = scores
    work["_sel"] = selected_mask

    subgroup_cols = [
        ("strategy_name", "strategy"),
        ("volatility_regime", "volatility_regime"),
        ("daily_trend", "trend_regime"),
        ("decision", "direction"),
        ("strat_session_period_num", "session_period"),
    ]
    for col, label in subgroup_cols:
        if col not in work.columns:
            continue
        for val, grp in work.groupby(col):
            m = compute_combined_metrics(grp, grp["_score"].to_numpy(), grp["_sel"].to_numpy(), is_comparable_prob=False)
            is_small = len(grp) < min_subgroup_samples
            rows.append(
                {
                    "policy": policy_name,
                    "target_coverage": target_coverage,
                    "subgroup_type": label,
                    "subgroup_value": str(val),
                    "pooled_fallback_applied": is_small,
                    "validated_subgroup": not is_small,
                    **m,
                }
            )
    return rows


def evaluate_combined_policies_on_fold(
    *,
    df_dev: pd.DataFrame,
    df_eval: pd.DataFrame,
    move_col: str = "oof_p_move_binary",
    meta_b_col: str = "p_meta_b",
    meta_c_col: str = "p_meta_c",
    target_coverages: tuple[float, ...] = (0.20, 0.30, 0.40),
    return_row_selections: bool = False,
) -> list[dict[str, Any]] | tuple[list[dict[str, Any]], pd.DataFrame]:
    """
    Compare all 6 policies on identical eligible timestamps using frozen empirical CDFs
    fitted strictly on df_dev (zero evaluation-batch ranking leakage).
    """
    req = {move_col, meta_b_col, meta_c_col, "meta_success_binary", "meta_outcome_multiclass", "direction_adjusted_forward_return"}
    if not req.issubset(df_dev.columns) or not req.issubset(df_eval.columns):
        raise ValueError("Missing required columns for combined policy evaluation.")

    results: list[dict[str, Any]] = []
    row_sel = pd.DataFrame(index=df_eval.index)

    all_mask = np.ones(len(df_eval), dtype=bool)
    row_sel["sel_strategy_alone"] = all_mask
    results.append(
        {
            "policy": "strategy_alone",
            "target_coverage": 1.0,
            "threshold_value": None,
            **compute_combined_metrics(df_eval, np.ones(len(df_eval)), all_mask, is_comparable_prob=False),
        }
    )

    dev_mv = df_dev[move_col].to_numpy(dtype=float)
    eval_mv = df_eval[move_col].to_numpy(dtype=float)
    dev_b = df_dev[meta_b_col].to_numpy(dtype=float)
    eval_b = df_eval[meta_b_col].to_numpy(dtype=float)
    dev_c = df_dev[meta_c_col].to_numpy(dtype=float)
    eval_c = df_eval[meta_c_col].to_numpy(dtype=float)

    # Frozen empirical CDFs fitted strictly on df_dev (prefix-invariant on df_eval)
    cdf_mv = fit_empirical_cdf(dev_mv)
    cdf_b = fit_empirical_cdf(dev_b)
    dev_blend = 0.5 * transform_empirical_cdf(cdf_mv, dev_mv) + 0.5 * transform_empirical_cdf(cdf_b, dev_b)
    eval_blend = 0.5 * transform_empirical_cdf(cdf_mv, eval_mv) + 0.5 * transform_empirical_cdf(cdf_b, eval_b)
    row_sel["score_bounded_combined_blend"] = eval_blend

    for cov in target_coverages:
        cov_tag = f"cov{int(round(cov * 100))}"
        thr_mv = learn_coverage_threshold(dev_mv, cov)
        mv_mask = eval_mv >= thr_mv
        row_sel[f"sel_movement_filter_alone_{cov_tag}"] = mv_mask
        results.append(
            {
                "policy": "movement_filter_alone",
                "target_coverage": cov,
                "threshold_value": round(thr_mv, 6),
                **compute_combined_metrics(df_eval, eval_mv, mv_mask, is_comparable_prob=False),
            }
        )

        thr_b = learn_coverage_threshold(dev_b, cov)
        b_mask = eval_b >= thr_b
        row_sel[f"sel_meta_model_b_alone_{cov_tag}"] = b_mask
        results.append(
            {
                "policy": "meta_model_b_alone",
                "target_coverage": cov,
                "threshold_value": round(thr_b, 6),
                **compute_combined_metrics(df_eval, eval_b, b_mask, is_comparable_prob=True, baseline_selected_mask=mv_mask),
            }
        )

        thr_c = learn_coverage_threshold(dev_c, cov)
        c_mask = eval_c >= thr_c
        row_sel[f"sel_model_c_alone_{cov_tag}"] = c_mask
        results.append(
            {
                "policy": "model_c_alone",
                "target_coverage": cov,
                "threshold_value": round(thr_c, 6),
                **compute_combined_metrics(df_eval, eval_c, c_mask, is_comparable_prob=True, baseline_selected_mask=mv_mask),
            }
        )

        pre_cov = min(1.0, float(np.sqrt(cov)))
        thr_pre = learn_coverage_threshold(dev_mv, pre_cov)
        dev_pass_pre = dev_b[dev_mv >= thr_pre]
        sub_cov = cov / max(pre_cov, 1e-6)
        thr_seq_b = learn_coverage_threshold(dev_pass_pre if len(dev_pass_pre) else dev_b, min(1.0, sub_cov))
        seq_mask = (eval_mv >= thr_pre) & (eval_b >= thr_seq_b)
        row_sel[f"sel_sequential_move_then_meta_b_{cov_tag}"] = seq_mask
        results.append(
            {
                "policy": "sequential_move_then_meta_b",
                "target_coverage": cov,
                "threshold_value": round(thr_seq_b, 6),
                **compute_combined_metrics(df_eval, eval_b, seq_mask, is_comparable_prob=False, baseline_selected_mask=mv_mask),
            }
        )

        thr_bl = learn_coverage_threshold(dev_blend, cov)
        bl_mask = eval_blend >= thr_bl
        row_sel[f"sel_bounded_combined_rank_blend_{cov_tag}"] = bl_mask
        results.append(
            {
                "policy": "bounded_combined_rank_blend",
                "target_coverage": cov,
                "threshold_value": round(thr_bl, 6),
                **compute_combined_metrics(df_eval, eval_blend, bl_mask, is_comparable_prob=False, baseline_selected_mask=mv_mask),
            }
        )

    return (results, row_sel) if return_row_selections else results


def select_retained_candidate(comparison_df: pd.DataFrame) -> dict[str, Any]:
    """
    Predefined candidate-retention rule:
    Retain the existing 99-feature movement model unless a combined/meta policy outperforms
    movement_filter_alone on correct_dir_precision AND per_eligible_opp_dir_adj_return
    across ALL evaluated folds and at least 2 of 3 coverage levels with paired CI lower bound > 0.
    """
    if comparison_df.empty:
        return {"retained_candidate": "full_99_baseline_control_binary_lr", "reason": "EMPTY_COMPARISON"}

    mv_rows = comparison_df[comparison_df["policy"] == "movement_filter_alone"].set_index(["eval_fold", "target_coverage"])
    folds = sorted(comparison_df["eval_fold"].unique())
    for pol in ("meta_model_b_alone", "model_c_alone", "sequential_move_then_meta_b", "bounded_combined_rank_blend"):
        sub = comparison_df[comparison_df["policy"] == pol]
        if sub.empty:
            continue
        folds_passed = 0
        for f_id in folds:
            f_sub = sub[sub["eval_fold"] == f_id]
            cov_wins = 0
            for _, r in f_sub.iterrows():
                key = (f_id, r["target_coverage"])
                if key not in mv_rows.index:
                    continue
                mv_r = mv_rows.loc[key]
                ci_lo = r.get("paired_opp_diff_ci95_low")
                if (
                    r["correct_dir_precision"] > mv_r["correct_dir_precision"]
                    and r["per_eligible_opp_dir_adj_return"] > mv_r["per_eligible_opp_dir_adj_return"]
                    and ci_lo is not None
                    and ci_lo > 0.0
                ):
                    cov_wins += 1
            if cov_wins >= 2:
                folds_passed += 1
        if folds_passed == len(folds) and len(folds) > 0:
            return {"retained_candidate": pol, "reason": "OUTPERFORMED_MOVEMENT_FILTER_ACROSS_ALL_FOLDS"}

    return {
        "retained_candidate": "full_99_baseline_control_binary_lr",
        "reason": "NO_COMBINED_POLICY_DEMONSTRATED_ROBUST_INCREMENTAL_IMPROVEMENT",
    }
