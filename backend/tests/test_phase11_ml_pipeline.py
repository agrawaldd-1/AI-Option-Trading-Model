from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app
from app.services.ml.configuration import MLConfig, load_ml_config
from app.services.ml.datasets.leakage import audit_ml_leakage
from app.services.ml.datasets.quality import audit_ml_dataset_quality
from app.services.ml.datasets.splitting import split_chronological_by_sessions
from app.services.ml.feature_registry import build_feature_registry
from app.services.ml.inference import predict_research_probabilities, validate_output_probabilities
from app.services.ml.labels.direction import classify_movement_label
from app.services.ml.labels.excursions import compute_excursions
from app.services.ml.labels.forward_returns import compute_forward_return
from app.services.ml.profiles import validate_research_profile
from app.services.patterns.geometry import IST, CandleBar


def _bar(day: int, hh: int, mm: int, o: float, h: float, l: float, c: float) -> CandleBar:
    ts_ist = datetime(2025, 3, day, hh, mm, tzinfo=IST)
    ts_utc = ts_ist.astimezone(timezone.utc)
    return CandleBar(
        timestamp=ts_utc,
        candle_close_time=ts_utc + timedelta(minutes=5),
        open=o,
        high=h,
        low=l,
        close=c,
        volume=1000.0,
    )


def test_ml_config_validation_and_profiles() -> None:
    cfg = load_ml_config()
    assert cfg.version == "1.1.1"
    assert cfg.dataset_version == "dataset_v1.1.1"

    raw = cfg.model_dump()
    raw["split_policy"]["train_ratio"] = 0.85
    with pytest.raises(ValidationError):
        MLConfig(**raw)

    spot = validate_research_profile("SPOT_RESEARCH_BASELINE", cfg)
    assert spot.require_derivatives is False

    with pytest.raises(ValueError):
        validate_research_profile("LIVE_ENRICHED_RESEARCH", cfg)


def test_feature_registry_counts() -> None:
    spot_reg = build_feature_registry(include_derivatives=False)
    deriv_reg = build_feature_registry(include_derivatives=True)
    assert len(deriv_reg) == len(spot_reg) + 9
    assert all(f.schema_version == "1.1.1" for f in deriv_reg)


def test_labels_forward_returns_and_excursions() -> None:
    b0 = _bar(10, 10, 0, 24000.0, 24010.0, 23990.0, 24000.0)
    b1 = _bar(10, 10, 5, 24000.0, 24050.0, 23995.0, 24040.0)
    b2 = _bar(10, 10, 10, 24040.0, 24060.0, 24020.0, 24050.0)
    b3 = _bar(10, 10, 15, 24050.0, 24080.0, 24040.0, 24075.0)
    b_next = _bar(11, 9, 15, 24100.0, 24120.0, 24090.0, 24110.0)

    r, err = compute_forward_return([b0, b1, b2, b3], 0, 3)
    assert err is None
    assert r == pytest.approx(0.003125, abs=1e-6)
    assert classify_movement_label(r, 0.0020) == "UP"
    assert classify_movement_label(-0.003, 0.0020) == "DOWN"
    assert classify_movement_label(0.0005, 0.0020) == "SIDEWAYS"

    mfe, mae, rng = compute_excursions([b0, b1, b2, b3], 0, 3)
    assert mfe > 0 and mae < 0 and rng > 0

    # Crossing session close must be rejected
    r_cross, err_cross = compute_forward_return([b3, b_next], 0, 1)
    assert r_cross is None
    assert err_cross == "HORIZON_CROSSES_SESSION_CLOSE"


def test_chronological_split_purging_and_leakage_audit() -> None:
    cfg = load_ml_config()
    rows = []
    for d in range(10, 20):
        for k in range(12):
            ts = datetime(2025, 3, d, 9, 30, tzinfo=IST) + timedelta(minutes=5 * k)
            av = ts + timedelta(minutes=5)
            rows.append({
                "decision_timestamp": ts.astimezone(timezone.utc),
                "available_at": av.astimezone(timezone.utc),
                "max_source_available_at": av.astimezone(timezone.utc),
                "session_date_ist": f"2025-03-{d:02d}",
                "f1": float(k),
                "label_end_time": (av + timedelta(minutes=15)).astimezone(timezone.utc),
                "movement_label": ["UP", "DOWN", "SIDEWAYS"][k % 3],
            })
    df = pd.DataFrame(rows)
    q = audit_ml_dataset_quality(df=df, required_cols=["f1"], optional_cols=[])
    assert q["quality_status"] == "PASSED"

    splits = split_chronological_by_sessions(df, cfg.split_policy, 3)
    leak = audit_ml_leakage(splits=splits, feature_cols=["f1"])
    assert leak["leakage_status"] == "PASSED"

    bad_leak = audit_ml_leakage(splits=splits, feature_cols=["f1", "forward_return"])
    assert bad_leak["leakage_status"] == "FAILED"


def test_inference_and_ml_api_honest_not_trained() -> None:
    ok_p, _ = validate_output_probabilities(0.4, 0.3, 0.3)
    assert ok_p is True
    bad_p, _ = validate_output_probabilities(0.5, 0.5, 0.5)
    assert bad_p is False

    client = TestClient(app)
    st = client.get("/api/v1/ml/status")
    assert st.status_code == 200
    assert st.json()["execution_authorized"] is False

    pred = client.get("/api/v1/ml/predictions/latest")
    assert pred.status_code == 200
    body = pred.json()
    assert body["model_status"] in ("NOT_TRAINED", "RESEARCH_CANDIDATE", "UNAVAILABLE", "REJECTED")
    assert body["probability_up"] is None
    assert body.get("production_approved", False) is False
    assert body["execution_authorized"] is False

    mon = client.get("/api/v1/ml/monitoring")
    assert mon.status_code == 200
    assert mon.json()["status"] == "NOT_AVAILABLE"
