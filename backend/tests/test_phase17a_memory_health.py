from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app
from app.services.ml.registry import _ARTIFACT_CACHE, load_portable_artifact


def test_health_live_ready_and_telemetry_auth(monkeypatch):
    s = Settings(
        APP_ENV="test",
        SECRET_KEY="test-secret-key-at-least-32-characters-long",
        RISK_OPERATOR_API_KEY="test-operator-key-at-least-24-chars",
    )
    monkeypatch.setattr("app.api.v1.risk.get_settings", lambda: s)
    client = TestClient(app)

    r_live = client.get("/api/v1/health/live")
    assert r_live.status_code == 200
    assert r_live.json()["status"] == "ok"
    assert r_live.json()["live_trading_enabled"] is False
    assert client.head("/api/v1/health/live").status_code == 200

    r_ready = client.get("/api/v1/health/ready")
    assert r_ready.status_code == 200
    assert r_ready.json()["status"] == "ready"
    assert client.head("/api/v1/health/ready").status_code == 200

    assert client.get("/api/v1/health/telemetry").status_code == 401
    r_tel = client.get(
        "/api/v1/health/telemetry",
        headers={"X-Risk-Auth-Token": s.RISK_OPERATOR_API_KEY},
    )
    assert r_tel.status_code == 200
    body = r_tel.json()
    assert body["memory"]["rss_mb"] >= 0
    assert body["live_trading_enabled"] is False


def test_load_portable_artifact_caches_once_per_process():
    art = Path("/models/ml_artifacts/bundle_cb12b16225ff/full_99_baseline_control/binary_movement_pipeline.joblib")
    if not art.exists():
        art = Path(__file__).resolve().parents[2] / "models/ml_artifacts/bundle_cb12b16225ff/full_99_baseline_control/binary_movement_pipeline.joblib"
    assert art.exists()
    _ARTIFACT_CACHE.clear()
    obj1 = load_portable_artifact(art)
    obj2 = load_portable_artifact(art)
    assert obj1 is obj2
