from typing import Any

import numpy as np
import pandas as pd


def audit_ml_dataset_quality(
    *,
    df: pd.DataFrame,
    required_cols: list[str],
    optional_cols: list[str],
) -> dict[str, Any]:
    """Audit duplicate timestamps, NaN/Inf in mandatory/optional columns, constant features, and class coverage."""
    if df.empty:
        return {
            "quality_status": "FAILED",
            "reason": "EMPTY_DATASET",
            "row_count": 0,
        }

    dup_ts = int(df["decision_timestamp"].duplicated().sum())
    nan_req: dict[str, int] = {}
    inf_req: dict[str, int] = {}
    for col in required_cols:
        if col not in df.columns:
            nan_req[col] = len(df)
            continue
        ser = pd.to_numeric(df[col], errors="coerce")
        n_nan = int(ser.isna().sum())
        n_inf = int(np.isinf(ser.dropna().to_numpy(dtype=float)).sum())
        if n_nan > 0:
            nan_req[col] = n_nan
        if n_inf > 0:
            inf_req[col] = n_inf

    inf_opt: dict[str, int] = {}
    for col in optional_cols:
        if col in df.columns:
            ser = pd.to_numeric(df[col], errors="coerce")
            n_inf = int(np.isinf(ser.dropna().to_numpy(dtype=float)).sum())
            if n_inf > 0:
                inf_opt[col] = n_inf

    constant_cols = [
        c for c in (required_cols + optional_cols)
        if c in df.columns and df[c].nunique(dropna=True) <= 1
    ]
    optional_missing_rates = {
        c: round(float(df[c].isna().mean()), 4)
        for c in optional_cols
        if c in df.columns and df[c].isna().any()
    }
    class_dist = {str(k): int(v) for k, v in df["movement_label"].value_counts().to_dict().items()}
    missing_classes = [c for c in ("UP", "DOWN", "SIDEWAYS") if class_dist.get(c, 0) == 0]

    passed = (
        dup_ts == 0
        and len(nan_req) == 0
        and len(inf_req) == 0
        and len(inf_opt) == 0
        and len(missing_classes) == 0
        and len(df) > 0
    )
    return {
        "quality_status": "PASSED" if passed else "FAILED",
        "row_count": int(len(df)),
        "duplicate_timestamps": dup_ts,
        "missing_required_columns": nan_req,
        "infinite_required_columns": inf_req,
        "infinite_optional_columns": inf_opt,
        "constant_columns": constant_cols,
        "optional_missing_rates": optional_missing_rates,
        "class_distribution": class_dist,
        "missing_classes": missing_classes,
    }


def compute_train_redundancy_report(
    *,
    train_df: pd.DataFrame,
    feature_cols: list[str],
    threshold: float = 0.95,
) -> dict[str, Any]:
    """
    Compute high-correlation redundancy pairs strictly on the development training split.
    Never inspects validation, calibration, or test holdout observations.
    """
    if train_df is None or train_df.empty:
        return {"reference_split": "train", "high_correlation_pair_count": 0, "high_correlation_pairs": []}
    num_cols = [c for c in feature_cols if c in train_df.columns and train_df[c].nunique(dropna=True) > 1]
    high_corr_pairs: list[dict[str, Any]] = []
    if len(num_cols) >= 2 and len(train_df) >= 10:
        corr_mat = train_df[num_cols].astype("float64").corr().abs()
        upper_cols = corr_mat.columns.tolist()
        for i_c in range(len(upper_cols)):
            for j_c in range(i_c + 1, len(upper_cols)):
                val = corr_mat.iat[i_c, j_c]
                if np.isfinite(val) and val >= threshold:
                    high_corr_pairs.append({
                        "feature_a": upper_cols[i_c],
                        "feature_b": upper_cols[j_c],
                        "abs_corr": round(float(val), 4),
                    })
        high_corr_pairs.sort(key=lambda x: x["abs_corr"], reverse=True)
    return {
        "reference_split": "train",
        "threshold": threshold,
        "high_correlation_pair_count": len(high_corr_pairs),
        "high_correlation_pairs": high_corr_pairs[:50],
    }


def compute_split_stability_report(
    *,
    splits: dict[str, pd.DataFrame],
    feature_cols: list[str],
) -> dict[str, Any]:
    """
    Evaluate feature distribution stability across non-holdout splits (train -> validation, calibration).
    Never inspects test holdout for feature selection.
    """
    tr = splits.get("train")
    if tr is None or tr.empty:
        return {"status": "UNAVAILABLE"}
    report: dict[str, Any] = {"reference_split": "train", "comparisons": {}}
    for sp_name in ("validation", "calibration"):
        sp = splits.get(sp_name)
        if sp is None or sp.empty:
            continue
        drifted: list[dict[str, Any]] = []
        for c in feature_cols:
            if c not in tr.columns or c not in sp.columns:
                continue
            s_tr = pd.to_numeric(tr[c], errors="coerce").dropna()
            s_sp = pd.to_numeric(sp[c], errors="coerce").dropna()
            if len(s_tr) < 10 or len(s_sp) < 10:
                continue
            std_tr = float(s_tr.std())
            if std_tr <= 1e-12:
                continue
            z_shift = abs(float(s_sp.mean()) - float(s_tr.mean())) / std_tr
            if z_shift >= 0.5:
                drifted.append({"feature": c, "std_mean_shift": round(z_shift, 4)})
        drifted.sort(key=lambda x: x["std_mean_shift"], reverse=True)
        report["comparisons"][sp_name] = {
            "shifted_feature_count_ge_0_5_std": len(drifted),
            "top_shifted_features": drifted[:15],
        }
    return report
