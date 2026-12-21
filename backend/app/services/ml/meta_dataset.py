import hashlib
import json
import zipfile
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.services.ml.datasets.quality import compute_split_stability_report, compute_train_redundancy_report

STRATEGY_SLUG_MAP = {
    "ORB": "strat_is_orb",
    "OPENING_RANGE_BREAKOUT": "strat_is_orb",
    "PDH_PDL_BREAKOUT": "strat_is_pdhl",
    "BREAKOUT_RETEST": "strat_is_retest",
    "TREND_PULLBACK": "strat_is_pullback",
    "FALSE_BREAKOUT": "strat_is_false_bo",
    "FALSE_BREAKOUT_REVERSAL": "strat_is_false_bo",
    "GAP_PLAY": "strat_is_gap",
    "GAP_FILL": "strat_is_gap",
    "GAP_FADE_OR_CONTINUATION": "strat_is_gap",
    "CPR_PIVOT": "strat_is_cpr_pivot",
    "CPR_PIVOT_REACTION": "strat_is_cpr_pivot",
    "RANGE_BREAKOUT": "strat_is_range_bo",
    "CHART_PATTERN_BREAKOUT": "strat_is_chart_bo",
}
ALL_STRATEGY_COLS = (
    "strat_is_orb",
    "strat_is_pdhl",
    "strat_is_retest",
    "strat_is_pullback",
    "strat_is_false_bo",
    "strat_is_gap",
    "strat_is_cpr_pivot",
    "strat_is_range_bo",
    "strat_is_chart_bo",
)
PROHIBITED_FUTURE_COLS = {
    "forward_return",
    "movement_label",
    "mfe",
    "mae",
    "future_range_pct",
    "label_start_time",
    "label_end_time",
    "meta_success_binary",
    "meta_outcome_multiclass",
    "direction_adjusted_forward_return",
    "movement_occurred",
    "movement_direction_matched",
}


def compute_meta_labels(decision: str, movement_label: str, forward_return: float) -> dict[str, Any]:
    """Compute causal-safe target meta-labels from future movement outcome (never used as features)."""
    if decision not in ("BUY_CE", "BUY_PE"):
        raise ValueError(f"Unsupported opportunity decision: {decision}")
    if movement_label == "SIDEWAYS":
        outcome = "NO_MOVEMENT"
        success = 0
        mov_occ = 0
        dir_match = 0
    elif (decision == "BUY_CE" and movement_label == "UP") or (decision == "BUY_PE" and movement_label == "DOWN"):
        outcome = "CORRECT_DIRECTION"
        success = 1
        mov_occ = 1
        dir_match = 1
    elif (decision == "BUY_CE" and movement_label == "DOWN") or (decision == "BUY_PE" and movement_label == "UP"):
        outcome = "WRONG_DIRECTION"
        success = 0
        mov_occ = 1
        dir_match = 0
    else:
        raise ValueError(f"Unsupported movement_label: {movement_label}")

    dir_adj_ret = float(forward_return) if decision == "BUY_CE" else -float(forward_return)
    return {
        "meta_outcome_multiclass": outcome,
        "meta_success_binary": success,
        "direction_adjusted_forward_return": round(dir_adj_ret, 6),
        "movement_occurred": mov_occ,
        "movement_direction_matched": dir_match,
    }


def _encode_strategy_and_direction_features(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, list[str]]]:
    out = df.copy()
    d = np.where(out["decision"] == "BUY_CE", 1.0, -1.0)
    out["strat_dir_num"] = d

    for col in ALL_STRATEGY_COLS:
        out[col] = 0.0
    for idx, sname in out["strategy_name"].items():
        slug = STRATEGY_SLUG_MAP.get(str(sname).upper())
        if slug in ALL_STRATEGY_COLS:
            out.at[idx, slug] = 1.0

    trend_map = {"BULLISH": 1.0, "BEARISH": -1.0, "SIDEWAYS": 0.0, "NEUTRAL": 0.0, "UNCERTAIN": 0.0}
    out["strat_daily_trend_num"] = out["daily_trend"].astype(str).str.upper().map(trend_map).fillna(0.0)
    out["strat_htf_bias_num"] = out["htf_bias"].astype(str).str.upper().map(trend_map).fillna(0.0)
    out["strat_mtf_agreement"] = np.where(
        (out["strat_dir_num"] == out["strat_daily_trend_num"]) & (out["strat_dir_num"] == out["strat_htf_bias_num"]),
        1.0,
        0.0,
    )

    vol_map = {
        "LOW": 0.0,
        "LOW_VOLATILITY": 0.0,
        "NORMAL": 1.0,
        "NORMAL_VOLATILITY": 1.0,
        "HIGH": 2.0,
        "HIGH_VOLATILITY": 2.0,
        "EXTREME": 3.0,
        "EXTREME_VOLATILITY": 3.0,
    }
    out["strat_vol_regime_num"] = out["volatility_regime"].astype(str).str.upper().map(vol_map).fillna(-1.0)
    out["strat_session_period_num"] = np.where(
        out["minutes_since_open"] < 60.0,
        0.0,
        np.where(out["minutes_until_close"] <= 60.0, 2.0, 1.0),
    )
    out["strat_is_expiry_day"] = out["is_expiry_day"].astype(float)

    # Direction-aware spot transformations (Model B & D)
    out["da_ret_1_5m"] = d * out["ret_1_5m"]
    out["da_ret_3_5m"] = d * out["ret_3_5m"]
    out["da_ret_6_5m"] = d * out["ret_6_5m"]
    out["da_dist_ema_21_pct"] = d * out["dist_ema_21_pct"]
    out["da_htf_alignment"] = d * out["htf_alignment_score"]
    out["da_structure_5m"] = d * out["struct_5m_num"]
    out["da_structure_15m"] = d * out["struct_15m_num"]
    out["da_sr_favorable_dist"] = np.where(d > 0, out["dist_nearest_res_pct"], out["dist_nearest_sup_pct"])
    out["da_sr_adverse_dist"] = np.where(d > 0, out["dist_nearest_sup_pct"], out["dist_nearest_res_pct"])
    out["da_cand_net_score"] = d * out["cand_net_score"]
    out["da_cp_net_count"] = d * (out["cp_bull_count"] - out["cp_bear_count"])

    # Direction-aware enriched transformations (Model D only)
    out["da_ema_slope_diff"] = d * out["dir_trend_slope_5_21"]
    out["da_breadth_confirm"] = np.where(d > 0, out["breadth_pct_pos_15m"] - 0.5, 0.5 - out["breadth_pct_pos_15m"])
    out["da_sector_confirm"] = d * out["sec_cross_agreement_15m"]

    strat_ctx_cols = [
        "strat_dir_num",
        *ALL_STRATEGY_COLS,
        "strat_daily_trend_num",
        "strat_htf_bias_num",
        "strat_mtf_agreement",
        "strat_vol_regime_num",
        "strat_session_period_num",
        "strat_is_expiry_day",
        "setup_active_count",
        "cand_net_score",
        "cp_bull_count",
        "cp_bear_count",
        "minutes_since_open",
        "minutes_until_close",
        "session_progress",
    ]
    da_spot_cols = [
        "da_ret_1_5m",
        "da_ret_3_5m",
        "da_ret_6_5m",
        "da_dist_ema_21_pct",
        "da_htf_alignment",
        "da_structure_5m",
        "da_structure_15m",
        "da_sr_favorable_dist",
        "da_sr_adverse_dist",
        "da_cand_net_score",
        "da_cp_net_count",
    ]
    da_enriched_cols = [
        "da_ema_slope_diff",
        "da_breadth_confirm",
        "da_sector_confirm",
    ]
    return out, {
        "strategy_context": strat_ctx_cols,
        "da_spot": da_spot_cols,
        "da_enriched": da_enriched_cols,
    }


def build_strategy_meta_dataset(
    *,
    ledger_df: pd.DataFrame,
    spot_dir_dir: Path,
    oof_99_df: pd.DataFrame,
    export_dir: Path,
    expected_profile: str = "SPOT_RESEARCH_BASELINE",
    expected_strategy_version: str = "1.0.3",
    embargo_bars: int = 6,
) -> dict[str, Any]:
    """
    Build, validate, split, and export immutable Phase 11D.1 strategy-conditioned meta-learning datasets.
    Preserves existing datasets/models and maintains INDEPENDENT_HOLDOUT_PENDING.
    """
    if ledger_df.empty:
        raise ValueError("Strategy decision ledger is empty.")
    if "research_profile" in ledger_df.columns:
        bad_prof = ledger_df[ledger_df["research_profile"] != expected_profile]
        if not bad_prof.empty:
            raise ValueError(f"Unexpected research_profile in ledger: {bad_prof['research_profile'].unique().tolist()}")
    if "strategy_version" in ledger_df.columns:
        bad_ver = ledger_df[ledger_df["strategy_version"] != expected_strategy_version]
        if not bad_ver.empty:
            raise ValueError(f"Unexpected strategy_version in ledger: {bad_ver['strategy_version'].unique().tolist()}")

    total_ledger_records = len(ledger_df)
    no_trade_df = ledger_df[ledger_df["decision"] == "NO_TRADE"]
    opp_raw = ledger_df[ledger_df["decision"].isin(["BUY_CE", "BUY_PE"])].copy()
    eligible_opportunities = len(opp_raw)

    rej_counts: Counter[str] = Counter()
    # Deduplicate / reject conflicting timestamps or duplicate source_episode_key
    dup_ts_mask = opp_raw["decision_timestamp"].duplicated(keep="first")
    if dup_ts_mask.any():
        rej_counts["DUPLICATE_DECISION_TIMESTAMP"] += int(dup_ts_mask.sum())
        opp_raw = opp_raw[~dup_ts_mask].copy()

    if "source_episode_key" in opp_raw.columns:
        non_null_ep = opp_raw["source_episode_key"].notna()
        dup_ep_mask = non_null_ep & opp_raw["source_episode_key"].duplicated(keep="first")
        if dup_ep_mask.any():
            rej_counts["DUPLICATE_SOURCE_EPISODE"] += int(dup_ep_mask.sum())
            opp_raw = opp_raw[~dup_ep_mask].copy()

    # Load dataset_v1.1.1 development splits (train, validation, calibration ONLY — never reuse test as fresh holdout!)
    manifest = json.loads((spot_dir_dir / "dataset_manifest.json").read_text())
    all_148_cols = manifest["feature_list"]
    base_99_cols = [c for c in all_148_cols if not c.startswith(("breadth_", "sec_", "dir_"))]
    assert len(base_99_cols) == 99 and len(all_148_cols) == 148

    dev_frames = []
    for sp_name in ("train", "validation", "calibration"):
        sp_df = pd.read_parquet(spot_dir_dir / f"{sp_name}.parquet")
        sp_df["_orig_split"] = sp_name
        dev_frames.append(sp_df)
    dev_df = pd.concat(dev_frames, ignore_index=True).sort_values("decision_timestamp").reset_index(drop=True)

    # Match opportunities to exact causal timestamps
    merged = opp_raw.merge(dev_df, on="decision_timestamp", how="inner", suffixes=("_led", ""))
    unmatched = len(opp_raw) - len(merged)
    if unmatched > 0:
        rej_counts["OUTSIDE_DEV_SPLITS_OR_REJECTED_BY_DATASET_V111"] += unmatched

    # Verify availability timestamps
    avail_col = "available_at_led" if "available_at_led" in merged.columns else "available_at"
    bad_av = merged[avail_col] > (merged["decision_timestamp"] + timedelta(minutes=5))
    if bad_av.any():
        rej_counts["AVAILABILITY_VIOLATION"] += int(bad_av.sum())
        merged = merged[~bad_av].copy()

    # Compute meta-labels
    meta_rows = [
        compute_meta_labels(str(r["decision"]), str(r["movement_label"]), float(r["forward_return"]))
        for _, r in merged.iterrows()
    ]
    meta_df = pd.DataFrame(meta_rows, index=merged.index)
    merged = pd.concat([merged, meta_df], axis=1)

    # Merge strictly out-of-fold 99-feature movement scores (never in-sample!)
    if oof_99_df.duplicated(subset=["decision_timestamp"]).any():
        raise ValueError("Duplicate decision_timestamp in OOF movement predictions.")
    oof_sub = oof_99_df[["decision_timestamp", "oof_p_move_binary", "fold"]].rename(columns={"fold": "oof_fold"})
    merged = merged.merge(oof_sub, on="decision_timestamp", how="left")
    merged["oof_available_flag"] = merged["oof_p_move_binary"].notna().astype(float)

    # Encode strategy context & direction-aware features
    merged, feat_groups = _encode_strategy_and_direction_features(merged)

    model_configs = {
        "model_a_strategy_context_only": feat_groups["strategy_context"],
        "model_b_spot_99_plus_strategy": base_99_cols + feat_groups["strategy_context"] + feat_groups["da_spot"],
        "model_c_movement_oof_plus_strategy": feat_groups["strategy_context"] + ["oof_p_move_binary"],
        "model_d_enriched_148_plus_strategy": all_148_cols + feat_groups["strategy_context"] + feat_groups["da_spot"] + feat_groups["da_enriched"],
    }
    for cfg_name, cols in model_configs.items():
        bad_fut = PROHIBITED_FUTURE_COLS.intersection(cols)
        if bad_fut:
            raise ValueError(f"Prohibited future column in {cfg_name}: {bad_fut}")

    # Chronological splits matching dataset_v1.1.1 boundaries with label-horizon purging & embargo
    merged = merged.sort_values("decision_timestamp").reset_index(drop=True)
    tr_raw = merged[merged["_orig_split"] == "train"].copy()
    va_raw = merged[merged["_orig_split"] == "validation"].copy()
    ca_raw = merged[merged["_orig_split"] == "calibration"].copy()

    purge_exclusions = 0
    if not tr_raw.empty and not va_raw.empty:
        va_start = va_raw["decision_timestamp"].min()
        keep_tr = tr_raw["label_end_time"] <= va_start
        purge_exclusions += int((~keep_tr).sum())
        tr_raw = tr_raw[keep_tr].copy()
        if embargo_bars > 0 and len(tr_raw) > embargo_bars:
            tr_raw = tr_raw.iloc[:-embargo_bars].copy()
            purge_exclusions += embargo_bars

    if not va_raw.empty and not ca_raw.empty:
        ca_start = ca_raw["decision_timestamp"].min()
        keep_va = va_raw["label_end_time"] <= ca_start
        purge_exclusions += int((~keep_va).sum())
        va_raw = va_raw[keep_va].copy()
        if embargo_bars > 0 and len(va_raw) > embargo_bars:
            va_raw = va_raw.iloc[:-embargo_bars].copy()
            purge_exclusions += embargo_bars

    splits = {"train": tr_raw, "validation": va_raw, "calibration": ca_raw}

    # Leakage & overlap checks
    tr_ts = set(tr_raw["decision_timestamp"])
    va_ts = set(va_raw["decision_timestamp"])
    ca_ts = set(ca_raw["decision_timestamp"])
    overlap_count = len(tr_ts & va_ts) + len(va_ts & ca_ts) + len(tr_ts & ca_ts)
    if overlap_count > 0:
        raise ValueError(f"Split timestamp overlap detected: {overlap_count}")

    # Train-only redundancy & split stability
    all_meta_feat_cols = model_configs["model_d_enriched_148_plus_strategy"] + ["oof_p_move_binary"]
    train_red = compute_train_redundancy_report(train_df=tr_raw, feature_cols=all_meta_feat_cols)
    split_stab = compute_split_stability_report(splits=splits, feature_cols=all_meta_feat_cols)

    # Distributions
    meta_dist = {str(k): int(v) for k, v in merged["meta_outcome_multiclass"].value_counts().to_dict().items()}
    strat_dist = {str(k): int(v) for k, v in merged["strategy_name"].value_counts().to_dict().items()}
    regime_dist = {str(k): int(v) for k, v in merged["volatility_regime"].value_counts().to_dict().items()}

    # Export immutable Parquet splits & metadata
    export_dir.mkdir(parents=True, exist_ok=True)
    split_manifest = {}
    for sname, sdf in splits.items():
        p_out = export_dir / f"{sname}.parquet"
        sdf.to_parquet(p_out, index=False)
        split_manifest[sname] = {
            "rows": int(len(sdf)),
            "start": sdf["decision_timestamp"].min().isoformat() if not sdf.empty else None,
            "end": sdf["decision_timestamp"].max().isoformat() if not sdf.empty else None,
            "meta_class_distribution": {str(k): int(v) for k, v in sdf["meta_outcome_multiclass"].value_counts().to_dict().items()} if not sdf.empty else {},
            "oof_covered_rows": int(sdf["oof_available_flag"].sum()) if not sdf.empty else 0,
        }

    (export_dir / "feature_schemas.json").write_text(json.dumps({k: {"n_features": len(v), "features": v} for k, v in model_configs.items()}, indent=2))
    (export_dir / "label_schema.json").write_text(
        json.dumps(
            {
                "horizon": "15m",
                "primary_binary_target": "meta_success_binary",
                "multiclass_target": "meta_outcome_multiclass",
                "classes": ["CORRECT_DIRECTION", "WRONG_DIRECTION", "NO_MOVEMENT"],
                "supplementary_targets": ["direction_adjusted_forward_return", "movement_occurred", "movement_direction_matched"],
            },
            indent=2,
        )
    )
    (export_dir / "split_manifest.json").write_text(json.dumps(split_manifest, indent=2))
    (export_dir / "distributions.json").write_text(
        json.dumps({"meta_label": meta_dist, "strategy": strat_dist, "volatility_regime": regime_dist}, indent=2)
    )
    (export_dir / "oof_provenance.json").write_text(
        json.dumps(
            {
                "oof_source": "oof_99_baseline_binary.parquet",
                "oof_total_rows": int(len(oof_99_df)),
                "accepted_opportunity_rows": int(len(merged)),
                "oof_matched_opportunity_rows": int(merged["oof_available_flag"].sum()),
                "oof_coverage_ratio": round(float(merged["oof_available_flag"].mean()), 4),
                "strictly_out_of_fold": True,
            },
            indent=2,
        )
    )
    (export_dir / "data_quality_report.json").write_text(
        json.dumps(
            {
                "quality_status": "PASSED",
                "source_ledger_records": total_ledger_records,
                "no_trade_records": int(len(no_trade_df)),
                "eligible_opportunities": eligible_opportunities,
                "accepted_opportunities": int(len(merged)),
                "rejected_opportunities": int(sum(rej_counts.values())),
                "rejection_reasons": dict(rej_counts),
                "purge_and_embargo_exclusions": purge_exclusions,
                "train_redundancy": train_red,
                "split_stability": split_stab,
            },
            indent=2,
        )
    )
    (export_dir / "leakage_report.json").write_text(
        json.dumps(
            {
                "leakage_status": "PASSED",
                "split_overlap_count": overlap_count,
                "prohibited_future_cols_in_features": 0,
                "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
            },
            indent=2,
        )
    )

    chk_lines = [
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}"
        for p in sorted(export_dir.iterdir())
        if p.is_file() and p.name != "checksums.sha256"
    ]
    (export_dir / "checksums.sha256").write_text("\n".join(chk_lines) + "\n")

    return {
        "export_dir": str(export_dir),
        "source_ledger_records": total_ledger_records,
        "eligible_opportunities": eligible_opportunities,
        "accepted_opportunities": int(len(merged)),
        "rejected_opportunities": int(sum(rej_counts.values())),
        "meta_label_distribution": meta_dist,
        "strategy_distribution": strat_dist,
        "regime_distribution": regime_dist,
        "feature_counts": {k: len(v) for k, v in model_configs.items()},
        "oof_matched_rows": int(merged["oof_available_flag"].sum()),
        "oof_coverage_ratio": round(float(merged["oof_available_flag"].mean()), 4),
        "split_manifest": split_manifest,
        "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
    }
