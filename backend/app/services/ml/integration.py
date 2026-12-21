from typing import Any

import numpy as np
import pandas as pd


def _session_precision_ci95(df_sig: pd.DataFrame) -> tuple[float | None, float | None]:
    if df_sig.empty or "session_date_ist" not in df_sig.columns:
        return None, None
    sess_precs = []
    for _, grp in df_sig.groupby("session_date_ist"):
        if len(grp) >= 1:
            sess_precs.append(float((grp["movement_label"] != "SIDEWAYS").mean()))
    if len(sess_precs) <= 1:
        return None, None
    mean_v = float(np.mean(sess_precs))
    se_v = float(np.std(sess_precs, ddof=1) / np.sqrt(len(sess_precs)))
    return round(mean_v - 1.96 * se_v, 4), round(mean_v + 1.96 * se_v, 4)


def evaluate_strategy_with_ml_oof(
    *,
    oof_df: pd.DataFrame,
    ledger_df: pd.DataFrame,
    score_col: str = "oof_p_move_binary",
    quantile_threshold: float = 0.70,
    eval_fold: int = 3,
    expected_profile: str = "SPOT_RESEARCH_BASELINE",
    expected_strategy_version: str = "1.0.3",
) -> list[dict[str, Any]]:
    """
    Match strictly out-of-fold ML movement probabilities to Phase 10.3 research strategy
    decisions by decision_timestamp. Enforces timestamp uniqueness, ledger profile/version
    matching, and earlier-fold-only threshold learning.
    Never claims options profitability from underlying NIFTY spot returns.
    """
    req_oof = {"fold", "candidate", "decision_timestamp", "movement_label", "forward_return", score_col}
    req_led = {"decision_timestamp", "decision", "strategy_name"}
    if not req_oof.issubset(oof_df.columns) or not req_led.issubset(ledger_df.columns):
        raise ValueError("Missing required columns for OOF strategy integration evaluation.")
    if oof_df.empty or ledger_df.empty:
        raise ValueError("OOF predictions and strategy ledger must both be non-empty.")

    if oof_df.duplicated(subset=["candidate", "decision_timestamp"]).any():
        raise ValueError("Duplicate (candidate, decision_timestamp) rows detected in OOF predictions.")

    led = ledger_df.copy()
    if "research_profile" in led.columns:
        led = led[led["research_profile"] == expected_profile]
    if "strategy_version" in led.columns:
        led = led[led["strategy_version"] == expected_strategy_version]
    if led.empty:
        raise ValueError(f"No strategy ledger rows match {expected_profile} v{expected_strategy_version}.")
    if led["decision_timestamp"].duplicated().any():
        raise ValueError("Duplicate decision_timestamp rows detected in strategy ledger.")
    if "available_at" in led.columns:
        bad_avail = led["available_at"] > (led["decision_timestamp"] + pd.Timedelta(minutes=5))
        if bad_avail.any():
            raise ValueError(f"Strategy ledger availability violation on {int(bad_avail.sum())} rows.")

    merged = oof_df.merge(led, on="decision_timestamp", how="inner")
    if merged.empty:
        raise ValueError("No matched decision_timestamps between OOF predictions and strategy ledger.")

    if "session_date_ist" not in merged.columns:
        merged["session_date_ist"] = pd.to_datetime(merged["decision_timestamp"], utc=True).dt.tz_convert("Asia/Kolkata").dt.date.astype(str)

    results: list[dict[str, Any]] = []
    for cand_name, grp in merged.groupby("candidate"):
        early = grp[grp["fold"] < eval_fold]
        later = grp[grp["fold"] == eval_fold]
        if early.empty or later.empty:
            continue

        thr = float(early[score_col].quantile(quantile_threshold))
        sig_only = later[later["decision"].isin(["BUY_CE", "BUY_PE"])].copy()
        sig_filt = sig_only[sig_only[score_col] >= thr].copy()
        n_total_sig = len(sig_only)

        for mode, sub in (("STRATEGY_ONLY", sig_only), ("STRATEGY_PLUS_ML_OOF_FILTER", sig_filt)):
            n_sig = len(sub)
            n_rej = n_total_sig - n_sig
            if n_sig > 0:
                mov_prec = float((sub["movement_label"] != "SIDEWAYS").mean())
                dir_agree = float(
                    (
                        ((sub["decision"] == "BUY_CE") & (sub["movement_label"] == "UP"))
                        | ((sub["decision"] == "BUY_PE") & (sub["movement_label"] == "DOWN"))
                    ).mean()
                )
                mean_ret = float(sub["forward_return"].mean())
                dir_adj_ret = float(
                    np.where(sub["decision"] == "BUY_CE", sub["forward_return"], -sub["forward_return"]).mean()
                )
                mean_abs_ret = float(sub["forward_return"].abs().mean())
                ci_lo, ci_hi = _session_precision_ci95(sub)
            else:
                mov_prec, dir_agree, mean_ret, dir_adj_ret, mean_abs_ret, ci_lo, ci_hi = 0.0, 0.0, 0.0, 0.0, 0.0, None, None

            results.append(
                {
                    "candidate": str(cand_name),
                    "mode": mode,
                    "eval_fold": int(eval_fold),
                    "threshold_learned_on_folds": f"<{eval_fold}",
                    "threshold_scale": "RAW_OOF_SCORE",
                    "threshold_value": round(thr, 6),
                    "signal_count": int(n_sig),
                    "rejection_count": int(n_rej),
                    "signal_coverage": round(n_sig / max(n_total_sig, 1), 4),
                    "movement_precision": round(mov_prec, 4),
                    "directional_agreement": round(dir_agree, 4),
                    "session_precision_ci95_low": ci_lo,
                    "session_precision_ci95_high": ci_hi,
                    "mean_spot_forward_return": round(mean_ret, 6),
                    "direction_adjusted_spot_return": round(dir_adj_ret, 6),
                    "mean_abs_spot_return": round(mean_abs_ret, 6),
                    "options_profitability_claimed": False,
                }
            )
    return results
