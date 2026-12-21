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
