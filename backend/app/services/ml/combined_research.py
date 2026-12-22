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
    """Compute session-block 95% CI on direction-adjusted return (and paired diff vs sel_b if given)."""
    if "session_date_ist" not in df_eval.columns:
        return {"n_sessions": 0, "ret_ci95_low": None, "ret_ci95_high": None, "paired_diff_ci95_low": None, "paired_diff_ci95_high": None}

    work = df_eval[["session_date_ist", "direction_adjusted_forward_return"]].copy()
    work["_sel_a"] = sel_a
    if sel_b is not None:
        work["_sel_b"] = sel_b

    sess_rets: list[float] = []
    paired_diffs: list[float] = []
    for _, grp in work.groupby("session_date_ist"):
        ga = grp[grp["_sel_a"]]
        if not ga.empty:
            ra = float(ga["direction_adjusted_forward_return"].mean())
            sess_rets.append(ra)
            if sel_b is not None:
                gb = grp[grp["_sel_b"]]
                if not gb.empty:
                    paired_diffs.append(ra - float(gb["direction_adjusted_forward_return"].mean()))

    n_s = len(sess_rets)
    if n_s > 1:
        m_r = float(np.mean(sess_rets))
        se_r = float(np.std(sess_rets, ddof=1) / np.sqrt(n_s))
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
        "n_sessions": n_s,
        "ret_ci95_low": r_lo,
        "ret_ci95_high": r_hi,
        "paired_diff_ci95_low": d_lo,
        "paired_diff_ci95_high": d_hi,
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
    dir_ret = float(df_eval.loc[selected_mask, "direction_adjusted_forward_return"].mean()) if selected_mask.any() else 0.0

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
        "mean_dir_adj_spot_return": round(dir_ret, 6),
        **ci,
        "options_profitability_claimed": False,
    }


def build_subgroup_stability_report(
    df_eval: pd.DataFrame,
    scores: np.ndarray,
    selected_mask: np.ndarray,
    *,
    min_subgroup_samples: int = 100,
) -> list[dict[str, Any]]:
    """
    Analyze performance by strategy, volatility regime, trend regime, direction, and session period.
    Flags small subgroups (n < min_subgroup_samples) as pooled_fallback_applied=True.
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
            rows.append(
                {
                    "subgroup_type": label,
                    "subgroup_value": str(val),
                    "pooled_fallback_applied": len(grp) < min_subgroup_samples,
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
) -> list[dict[str, Any]]:
    """
    Compare strategy_alone, movement_filter_alone, meta_model_b_alone, model_c_alone,
    sequential_move_then_meta_b, and bounded_combined_rank_blend on identical eligible timestamps.
    """
    req = {move_col, meta_b_col, meta_c_col, "meta_success_binary", "meta_outcome_multiclass", "direction_adjusted_forward_return"}
    if not req.issubset(df_dev.columns) or not req.issubset(df_eval.columns):
        raise ValueError("Missing required columns for combined policy evaluation.")

    results: list[dict[str, Any]] = []
    # Strategy alone (100% coverage)
    all_mask = np.ones(len(df_eval), dtype=bool)
    results.append(
        {
            "policy": "strategy_alone",
            "target_coverage": 1.0,
            **compute_combined_metrics(df_eval, np.ones(len(df_eval)), all_mask, is_comparable_prob=False),
        }
    )

    dev_mv = df_dev[move_col].to_numpy(dtype=float)
    eval_mv = df_eval[move_col].to_numpy(dtype=float)
    dev_b = df_dev[meta_b_col].to_numpy(dtype=float)
    eval_b = df_eval[meta_b_col].to_numpy(dtype=float)
    dev_c = df_dev[meta_c_col].to_numpy(dtype=float)
    eval_c = df_eval[meta_c_col].to_numpy(dtype=float)

    # Rank blend (never interpreted as a calibrated joint probability)
    dev_blend = 0.5 * pd.Series(dev_mv).rank(pct=True).to_numpy() + 0.5 * pd.Series(dev_b).rank(pct=True).to_numpy()
    eval_blend = 0.5 * pd.Series(eval_mv).rank(pct=True).to_numpy() + 0.5 * pd.Series(eval_b).rank(pct=True).to_numpy()

    for cov in target_coverages:
        thr_mv = learn_coverage_threshold(dev_mv, cov)
        mv_mask = eval_mv >= thr_mv
        results.append(
            {
                "policy": "movement_filter_alone",
                "target_coverage": cov,
                **compute_combined_metrics(df_eval, eval_mv, mv_mask, is_comparable_prob=False),
            }
        )

        thr_b = learn_coverage_threshold(dev_b, cov)
        results.append(
            {
                "policy": "meta_model_b_alone",
                "target_coverage": cov,
                **compute_combined_metrics(df_eval, eval_b, eval_b >= thr_b, is_comparable_prob=True, baseline_selected_mask=mv_mask),
            }
        )

        thr_c = learn_coverage_threshold(dev_c, cov)
        results.append(
            {
                "policy": "model_c_alone",
                "target_coverage": cov,
                **compute_combined_metrics(df_eval, eval_c, eval_c >= thr_c, is_comparable_prob=True, baseline_selected_mask=mv_mask),
            }
        )

        # Sequential filter: first pass movement prefilter (top sqrt(cov)), then meta_b to hit target cov
        pre_cov = min(1.0, float(np.sqrt(cov)))
        thr_pre = learn_coverage_threshold(dev_mv, pre_cov)
        dev_pass_pre = dev_b[dev_mv >= thr_pre]
        sub_cov = cov / max(pre_cov, 1e-6)
        thr_seq_b = learn_coverage_threshold(dev_pass_pre if len(dev_pass_pre) else dev_b, min(1.0, sub_cov))
        seq_mask = (eval_mv >= thr_pre) & (eval_b >= thr_seq_b)
        results.append(
            {
                "policy": "sequential_move_then_meta_b",
                "target_coverage": cov,
                **compute_combined_metrics(df_eval, eval_b, seq_mask, is_comparable_prob=False, baseline_selected_mask=mv_mask),
            }
        )

        thr_bl = learn_coverage_threshold(dev_blend, cov)
        results.append(
            {
                "policy": "bounded_combined_rank_blend",
                "target_coverage": cov,
                **compute_combined_metrics(df_eval, eval_blend, eval_blend >= thr_bl, is_comparable_prob=False, baseline_selected_mask=mv_mask),
            }
        )

    return results
