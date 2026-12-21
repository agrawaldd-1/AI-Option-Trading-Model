from typing import Any

import pandas as pd


_PROHIBITED_FEATURE_NAMES = frozenset({
    "forward_return",
    "movement_label",
    "mfe",
    "mae",
    "future_range_pct",
    "label_start_time",
    "label_end_time",
    "target",
})

_REQUIRED_SPLITS = ("train", "validation", "calibration", "test")


def audit_ml_leakage(
    *,
    splits: dict[str, pd.DataFrame],
    feature_cols: list[str],
) -> dict[str, Any]:
    """Verify strict point-in-time causality, split presence/ordering, zero overlap, and target exclusion."""
    prohibited_in_features = [c for c in feature_cols if c in _PROHIBITED_FEATURE_NAMES]
    missing_or_empty_splits = [
        name for name in _REQUIRED_SPLITS
        if name not in splits or splits[name] is None or splits[name].empty
    ]

    avail_violations = 0
    order_violations = 0
    purge_violations = 0
    overlap_count = 0

    all_ts_sets: dict[str, set[Any]] = {}
    split_ranges: dict[str, tuple[Any, Any]] = {}

    for name in _REQUIRED_SPLITS:
        sdf = splits.get(name)
        if sdf is None or sdf.empty:
            continue
        if "available_at" in sdf.columns and "decision_timestamp" in sdf.columns:
            avail_violations += int((sdf["available_at"] < sdf["decision_timestamp"]).sum())
        if "max_source_available_at" in sdf.columns:
            avail_violations += int((sdf["max_source_available_at"] > sdf["available_at"]).sum())
        all_ts_sets[name] = set(sdf["decision_timestamp"].tolist())
        split_ranges[name] = (sdf["decision_timestamp"].min(), sdf["decision_timestamp"].max())

    ordered = [n for n in _REQUIRED_SPLITS if n in split_ranges]
    for i in range(len(ordered) - 1):
        a, b = ordered[i], ordered[i + 1]
        if split_ranges[a][1] >= split_ranges[b][0]:
            order_violations += 1
        overlap_count += len(all_ts_sets[a].intersection(all_ts_sets[b]))
        sdf_a = splits[a]
        if "label_end_time" in sdf_a.columns:
            purge_violations += int((sdf_a["label_end_time"] > split_ranges[b][0]).sum())

    passed = (
        len(missing_or_empty_splits) == 0
        and len(prohibited_in_features) == 0
        and avail_violations == 0
        and order_violations == 0
        and overlap_count == 0
        and purge_violations == 0
    )
    return {
        "leakage_status": "PASSED" if passed else "FAILED",
        "missing_or_empty_splits": missing_or_empty_splits,
        "prohibited_features_found": prohibited_in_features,
        "availability_violations": avail_violations,
        "chronological_order_violations": order_violations,
        "split_overlap_count": overlap_count,
        "purge_boundary_violations": purge_violations,
    }
