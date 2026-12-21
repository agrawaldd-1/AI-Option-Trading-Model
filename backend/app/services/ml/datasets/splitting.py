from datetime import datetime
from typing import Any

import pandas as pd

from app.services.ml.configuration import SplitPolicyConfig


def split_chronological_by_sessions(
    df: pd.DataFrame,
    policy: SplitPolicyConfig,
    horizon_bars: int,
    stats_out: dict[str, int] | None = None,
) -> dict[str, pd.DataFrame]:
    """
    Chronologically split a time-ordered DataFrame by IST trading sessions (60/15/10/15),
    purging samples whose label window crosses into the next split and applying embargo_bars.
    """
    if df.empty:
        return {"train": df.copy(), "validation": df.copy(), "calibration": df.copy(), "test": df.copy()}

    df = df.sort_values("decision_timestamp").reset_index(drop=True)
    sessions = list(dict.fromkeys(df["session_date_ist"].tolist()))
    n_sess = len(sessions)
    if n_sess < 4:
        raise ValueError(f"Need at least 4 distinct trading sessions to split, got {n_sess}.")

    i_train = max(1, int(n_sess * policy.train_ratio))
    i_val = max(i_train + 1, int(n_sess * (policy.train_ratio + policy.validation_ratio)))
    i_cal = max(i_val + 1, int(n_sess * (policy.train_ratio + policy.validation_ratio + policy.calibration_ratio)))
    i_cal = min(i_cal, n_sess - 1)

    train_sess = set(sessions[:i_train])
    val_sess = set(sessions[i_train:i_val])
    cal_sess = set(sessions[i_val:i_cal])
    test_sess = set(sessions[i_cal:])

    raw_splits = {
        "train": df[df["session_date_ist"].isin(train_sess)].copy(),
        "validation": df[df["session_date_ist"].isin(val_sess)].copy(),
        "calibration": df[df["session_date_ist"].isin(cal_sess)].copy(),
        "test": df[df["session_date_ist"].isin(test_sess)].copy(),
    }

    purged = 0
    embargoed = 0
    ordered_names = ["train", "validation", "calibration", "test"]
    for idx in range(len(ordered_names) - 1):
        cur_name = ordered_names[idx]
        nxt_name = ordered_names[idx + 1]
        cur_df = raw_splits[cur_name]
        nxt_df = raw_splits[nxt_name]
        if cur_df.empty or nxt_df.empty:
            continue
        nxt_start: datetime = nxt_df["decision_timestamp"].min()
        if policy.purge_overlapping_horizons and "label_end_time" in cur_df.columns:
            before_p = len(cur_df)
            cur_df = cur_df[cur_df["label_end_time"] <= nxt_start].copy()
            purged += before_p - len(cur_df)
        if policy.embargo_bars > 0 and len(nxt_df) > policy.embargo_bars:
            embargoed += policy.embargo_bars
            nxt_df = nxt_df.iloc[policy.embargo_bars :].copy()
        raw_splits[cur_name] = cur_df.reset_index(drop=True)
        raw_splits[nxt_name] = nxt_df.reset_index(drop=True)

    if stats_out is not None:
        stats_out["purge_exclusions"] = purged
        stats_out["embargo_exclusions"] = embargoed
    return raw_splits
