import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

from app.services.ml.meta_dataset import (
    PROHIBITED_FUTURE_COLS,
    build_strategy_meta_dataset,
    compute_meta_labels,
)


def test_meta_label_ce_pe_correctness() -> None:
    c1 = compute_meta_labels("BUY_CE", "UP", 0.0025)
    assert c1["meta_outcome_multiclass"] == "CORRECT_DIRECTION"
    assert c1["meta_success_binary"] == 1
    assert c1["direction_adjusted_forward_return"] == 0.0025

    c2 = compute_meta_labels("BUY_PE", "UP", 0.0025)
    assert c2["meta_outcome_multiclass"] == "WRONG_DIRECTION"
    assert c2["meta_success_binary"] == 0
    assert c2["direction_adjusted_forward_return"] == -0.0025

    c3 = compute_meta_labels("BUY_PE", "DOWN", -0.0030)
    assert c3["meta_outcome_multiclass"] == "CORRECT_DIRECTION"
    assert c3["meta_success_binary"] == 1
    assert c3["direction_adjusted_forward_return"] == 0.0030

    c4 = compute_meta_labels("BUY_CE", "SIDEWAYS", 0.0002)
    assert c4["meta_outcome_multiclass"] == "NO_MOVEMENT"
    assert c4["meta_success_binary"] == 0
    assert c4["movement_occurred"] == 0


def test_build_strategy_meta_dataset_validation_and_leakage_guards(tmp_path: Path) -> None:
    # Build synthetic spot_directional folder matching 148 feature schema
    spot_dir = tmp_path / "spot_dir"
    spot_dir.mkdir(parents=True, exist_ok=True)
    # Use real 148 feature names from feature_registry
    from app.services.ml.feature_registry import build_feature_registry

    all_148 = [f.feature_name for f in build_feature_registry(include_derivatives=False, include_directional=True, schema_version="1.1.1")]
    (spot_dir / "dataset_manifest.json").write_text(json.dumps({"feature_list": all_148}))

    t0 = datetime(2026, 1, 5, 3, 45, tzinfo=timezone.utc)
    rows_dev = []
    for i in range(40):
        ts = t0 + timedelta(minutes=5 * i)
        r = {
            "decision_timestamp": ts,
            "available_at": ts + timedelta(minutes=5),
            "session_date_ist": "2026-01-05" if i < 25 else ("2026-01-06" if i < 33 else "2026-01-07"),
            "spot_close": 24000.0 + i,
            "label_start_time": ts + timedelta(minutes=5),
            "label_end_time": ts + timedelta(minutes=20),
            "forward_return": 0.002 if i % 3 == 0 else (-0.002 if i % 3 == 1 else 0.0),
            "movement_label": "UP" if i % 3 == 0 else ("DOWN" if i % 3 == 1 else "SIDEWAYS"),
        }
        for j, c in enumerate(all_148):
            r[c] = float((i + j) % 7) * 0.01
        rows_dev.append(r)

    dev_df = pd.DataFrame(rows_dev)
    dev_df.iloc[:25].to_parquet(spot_dir / "train.parquet", index=False)
    dev_df.iloc[25:33].to_parquet(spot_dir / "validation.parquet", index=False)
    dev_df.iloc[33:].to_parquet(spot_dir / "calibration.parquet", index=False)

    led_rows = []
    for i in range(40):
        ts = t0 + timedelta(minutes=5 * i)
        led_rows.append(
            {
                "decision_timestamp": ts,
                "available_at": ts + timedelta(minutes=5),
                "research_profile": "SPOT_RESEARCH_BASELINE",
                "strategy_version": "1.0.3",
                "decision": "BUY_CE" if i % 2 == 0 else ("BUY_PE" if i % 4 == 1 else "NO_TRADE"),
                "strategy_name": "CPR_PIVOT_REACTION",
                "source_episode_key": f"ep_{i}",
                "daily_trend": "BULLISH",
                "htf_bias": "BULLISH",
                "volatility_regime": "NORMAL_VOLATILITY",
            }
        )
    # Inject conflicting duplicate timestamp (BUY_CE vs BUY_PE) -> BOTH must be rejected
    conf_row = dict(led_rows[0])
    conf_row["decision"] = "BUY_PE"
    led_rows.append(conf_row)
    led_df = pd.DataFrame(led_rows)

    # Wrong strategy_version must fail closed
    bad_led = led_df.copy()
    bad_led["strategy_version"] = "0.9.0"
    with pytest.raises(ValueError, match="Unexpected strategy_version"):
        build_strategy_meta_dataset(
            ledger_df=bad_led,
            spot_dir_dir=spot_dir,
            oof_99_df=pd.DataFrame(columns=["decision_timestamp", "oof_p_move_binary", "fold"]),
            export_dir=tmp_path / "out_bad",
            embargo_bars=1,
            verify_checksums=False,
        )

    # Partial OOF coverage (first 10 rows only)
    oof_df = pd.DataFrame(
        [
            {"decision_timestamp": t0 + timedelta(minutes=5 * i), "oof_p_move_binary": 0.45, "fold": 1}
            for i in range(10)
        ]
    )
    out_dir = tmp_path / "meta_out"
    summary = build_strategy_meta_dataset(
        ledger_df=led_df,
        spot_dir_dir=spot_dir,
        oof_99_df=oof_df,
        export_dir=out_dir,
        embargo_bars=1,
        verify_checksums=False,
    )
    assert summary["rejected_opportunities"] >= 2
    assert summary["feature_counts"] == {
        "model_a_strategy_context_only": 23,
        "model_b_spot_99_plus_strategy": 126,
        "model_c_movement_oof_plus_strategy": 24,
        "model_d_enriched_148_plus_strategy": 178,
    }
    assert 0.0 < summary["oof_coverage_ratio"] < 1.0

    # Verify schemas have zero duplicates, exclude prohibited future columns, and checksums match
    schemas = json.loads((out_dir / "feature_schemas.json").read_text())
    for cfg in schemas.values():
        assert len(cfg["features"]) == len(set(cfg["features"]))
        assert not PROHIBITED_FUTURE_COLS.intersection(cfg["features"])
    q_rep = json.loads((out_dir / "data_quality_report.json").read_text())
    assert "CONFLICTING_DUPLICATE_TIMESTAMP" in q_rep["rejection_reasons"]
    l_rep = json.loads((out_dir / "leakage_report.json").read_text())
    assert l_rep["session_overlap_count"] == 0 and l_rep["episode_overlap_count"] == 0
    for line in (out_dir / "checksums.sha256").read_text().strip().splitlines():
        exp_h, fname = line.split()
        assert hashlib.sha256((out_dir / fname).read_bytes()).hexdigest() == exp_h
