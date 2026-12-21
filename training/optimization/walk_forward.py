from typing import Any

import pandas as pd


def generate_expanding_session_folds(
    df: pd.DataFrame,
    n_folds: int = 4,
    min_train_sessions: int = 120,
    embargo_bars: int = 6,
) -> list[tuple[pd.DataFrame, pd.DataFrame]]:
    """Expanding-window chronological walk-forward folds with label purging and embargo."""
    sessions = list(dict.fromkeys(df["session_date_ist"].tolist()))
    if len(sessions) <= min_train_sessions:
        return []
    step = max(1, (len(sessions) - min_train_sessions) // n_folds)
    folds: list[tuple[pd.DataFrame, pd.DataFrame]] = []
    for k in range(n_folds):
        tr_end_idx = min_train_sessions + k * step
        val_end_idx = min(len(sessions), tr_end_idx + step)
        if tr_end_idx >= len(sessions) or val_end_idx <= tr_end_idx:
            break
        tr_sess = set(sessions[:tr_end_idx])
        val_sess = set(sessions[tr_end_idx:val_end_idx])
        tr_df = df[df["session_date_ist"].isin(tr_sess)].copy()
        val_df = df[df["session_date_ist"].isin(val_sess)].copy()
        if not tr_df.empty and not val_df.empty:
            val_start = val_df["decision_timestamp"].min()
            if "label_end_time" in tr_df.columns:
                tr_df = tr_df[tr_df["label_end_time"] <= val_start].copy()
            if embargo_bars > 0 and len(val_df) > embargo_bars:
                val_df = val_df.iloc[embargo_bars:].copy()
            folds.append((tr_df, val_df))
    return folds
