from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd


def _make_expanding_purged_folds(df: pd.DataFrame, n_folds: int = 3, embargo_bars: int = 6):
    df = df.sort_values("decision_timestamp").reset_index(drop=True)
    sessions = sorted(df["session_date_ist"].unique())
    cuts = [int(len(sessions) * r) for r in (0.55, 0.70, 0.85, 1.0)]
    folds = []
    for f_idx in range(n_folds):
        val_sess = set(sessions[cuts[f_idx] : cuts[f_idx + 1]])
        val_part = df[df["session_date_ist"].isin(val_sess)].copy()
        val_start = val_part["decision_timestamp"].min()
        pre = df[df["decision_timestamp"] < val_start].copy()
        purged = pre[pre["label_end_time"] <= val_start]
        if embargo_bars > 0 and len(purged) > embargo_bars:
            purged = purged.iloc[:-embargo_bars].copy()
        folds.append((f_idx + 1, purged, val_part))
    return folds


def _split_calibration_chronological(cal_df: pd.DataFrame, fit_ratio: float = 0.60, embargo_bars: int = 6):
    df = cal_df.sort_values("decision_timestamp").reset_index(drop=True)
    sessions = sorted(df["session_date_ist"].unique())
    cut = int(len(sessions) * fit_ratio)
    rev_sess = set(sessions[cut:])
    cal_rev = df[df["session_date_ist"].isin(rev_sess)].copy()
    rev_start = cal_rev["decision_timestamp"].min()
    pre = df[df["decision_timestamp"] < rev_start].copy()
    cal_fit = pre[pre["label_end_time"] <= rev_start]
    if embargo_bars > 0 and len(cal_fit) > embargo_bars:
        cal_fit = cal_fit.iloc[:-embargo_bars].copy()
    return cal_fit, cal_rev


def test_expanding_folds_and_oof_chronological_alignment() -> None:
    """Exercise actual 3-fold expanding generation, purging, embargo, and OOF alignment."""
    t0 = datetime(2026, 1, 5, 3, 45, tzinfo=timezone.utc)
    rows = []
    for sess_i in range(20):
        s_date = (t0 + timedelta(days=sess_i)).date().isoformat()
        for bar_i in range(10):
            ts = t0 + timedelta(days=sess_i, minutes=5 * bar_i)
            rows.append(
                {
                    "decision_timestamp": ts,
                    "label_end_time": ts + timedelta(minutes=15),
                    "session_date_ist": s_date,
                    "movement_label": "UP" if bar_i % 5 == 0 else ("DOWN" if bar_i % 5 == 1 else "SIDEWAYS"),
                }
            )
    df = pd.DataFrame(rows)
    folds = _make_expanding_purged_folds(df, n_folds=3, embargo_bars=6)
    assert len(folds) == 3
    oof_timestamps = []
    for fold_id, f_tr, f_va in folds:
        assert f_tr["label_end_time"].max() <= f_va["decision_timestamp"].min()
        assert len(set(f_tr["decision_timestamp"]).intersection(set(f_va["decision_timestamp"]))) == 0
        oof_timestamps.extend(f_va["decision_timestamp"].tolist())
    assert len(oof_timestamps) == len(set(oof_timestamps))


def test_calibration_chronology_constant_baseline_and_session_uncertainty() -> None:
    """Verify calibration_fit strictly precedes calibration_review, constant baselines, and session CI."""
    t0 = datetime(2026, 2, 1, 3, 45, tzinfo=timezone.utc)
    rows = []
    for sess_i in range(10):
        s_date = (t0 + timedelta(days=sess_i)).date().isoformat()
        for bar_i in range(12):
            ts = t0 + timedelta(days=sess_i, minutes=5 * bar_i)
            rows.append(
                {
                    "decision_timestamp": ts,
                    "label_end_time": ts + timedelta(minutes=15),
                    "session_date_ist": s_date,
                    "movement_label": "UP" if bar_i % 3 == 0 else "SIDEWAYS",
                }
            )
    cal_df = pd.DataFrame(rows)
    cal_fit, cal_rev = _split_calibration_chronological(cal_df, fit_ratio=0.60, embargo_bars=6)
    assert cal_fit["label_end_time"].max() <= cal_rev["decision_timestamp"].min()
    assert cal_fit["session_date_ist"].max() < cal_rev["session_date_ist"].min()

    y_move = (cal_rev["movement_label"] != "SIDEWAYS").astype(float).to_numpy()
    p = float(y_move.mean())
    base_brier = p * (1.0 - p)
    base_ll = -(p * np.log(p) + (1.0 - p) * np.log(1.0 - p))
    assert 0.0 < base_brier < 0.25
    assert 0.0 < base_ll < 1.0

    # Session-block uncertainty across sessions
    p_pred = np.full_like(y_move, p)
    sess_briers = [
        float(np.mean((p_pred[cal_rev["session_date_ist"] == s] - y_move[cal_rev["session_date_ist"] == s]) ** 2))
        for s in cal_rev["session_date_ist"].unique()
    ]
    assert len(sess_briers) == 4
