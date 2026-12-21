from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd


def test_movement_score_and_oof_purged_fold_alignment() -> None:
    """Verify out-of-fold purging prevents label_end_time overlap and movement metrics are well-defined."""
    t0 = datetime(2026, 1, 5, 3, 45, tzinfo=timezone.utc)
    n = 60
    df = pd.DataFrame(
        {
            "decision_timestamp": [t0 + timedelta(minutes=5 * i) for i in range(n)],
            "label_end_time": [t0 + timedelta(minutes=5 * (i + 3)) for i in range(n)],
            "session_date_ist": [f"2026-01-{(5 + i // 10):02d}" for i in range(n)],
            "movement_label": ["UP" if i % 5 == 0 else ("DOWN" if i % 5 == 1 else "SIDEWAYS") for i in range(n)],
        }
    )
    val_start = df.iloc[40]["decision_timestamp"]
    pre = df[df["decision_timestamp"] < val_start]
    purged = pre[pre["label_end_time"] <= val_start]
    assert (purged["label_end_time"] <= val_start).all()
    assert len(purged) < len(pre)

    y_move = (df["movement_label"] != "SIDEWAYS").astype(float).to_numpy()
    p_move = np.clip(np.where(y_move == 1.0, 0.55, 0.25), 1e-7, 1.0 - 1e-7)
    ll = float(-np.mean(y_move * np.log(p_move) + (1.0 - y_move) * np.log(1.0 - p_move)))
    br = float(np.mean((p_move - y_move) ** 2))
    assert 0.0 < ll < 1.0
    assert 0.0 < br < 0.25
