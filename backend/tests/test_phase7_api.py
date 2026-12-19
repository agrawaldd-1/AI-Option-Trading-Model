from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.main import app
from app.models.chart_patterns import DetectedChartPattern
from app.models.instrument import Instrument
from app.repositories.chart_patterns import ChartPatternRepository
from app.services.chart_patterns.base import ChartLifecycleEventRecord, ChartPatternResult
from app.services.chart_patterns.configuration import load_chart_patterns_config

UTC = ZoneInfo("UTC")


def _pg_available() -> bool:
    if "postgresql" not in get_settings().DATABASE_URL:
        return False
    try:
        db = SessionLocal()
        db.execute(text("SELECT 1"))
        db.close()
        return True
    except Exception:
        return False


def test_chart_patterns_definitions_endpoint() -> None:
    client = TestClient(app)
    res = client.get("/api/v1/chart-patterns/definitions")
    assert res.status_code == 200
    body = res.json()
    assert body["count"] == 18


@pytest.mark.skipif(not _pg_available(), reason="PostgreSQL database not available")
def test_postgres_chart_pattern_point_in_time_api() -> None:
    db = SessionLocal()
    client = TestClient(app)
    try:
        inst = db.query(Instrument).filter(Instrument.symbol == "NSE:NIFTY50-INDEX").first()
        if inst is None:
            pytest.skip("NSE:NIFTY50-INDEX not seeded")

        cfg = load_chart_patterns_config()
        repo = ChartPatternRepository(db)
        def_map = repo.sync_definitions(cfg)

        t0 = datetime(2099, 2, 1, 4, 0, tzinfo=UTC)
        t1 = t0 + timedelta(minutes=15)
        uid = "NSE:NIFTY50-INDEX:15m:SYMMETRICAL_TRIANGLE:1.0.0:pit_test"

        pat = ChartPatternResult(
            pattern_uid=uid,
            pattern_type="SYMMETRICAL_TRIANGLE",
            category="CONTINUATION",
            instrument="NSE:NIFTY50-INDEX",
            timeframe="15m",
            direction_hypothesis="NEUTRAL",
            status="CONFIRMED",
            formation_start=t0 - timedelta(hours=2),
            formation_end=t0 - timedelta(minutes=15),
            detected_at=t0,
            available_at=t0,
            confirmed_at=t1,
            breakout_timestamp=t1,
            breakout_direction="BULLISH",
            retest_status="RETEST_PENDING",
            reference_boundary=24100.0,
            invalidation_level=24000.0,
            configuration_hash=cfg.config_hash,
            dataset_version="test_cp_pit",
        )
        evs = [
            ChartLifecycleEventRecord(uid, "DETECTED", t0 - timedelta(minutes=15), t0, None, "PENDING_CONFIRMATION", 24050.0, 24100.0),
            ChartLifecycleEventRecord(uid, "CONFIRMED", t1 - timedelta(minutes=15), t1, "PENDING_CONFIRMATION", "CONFIRMED", 24120.0, 24100.0),
        ]
        repo.persist_patterns(inst.id, "15m", [pat], evs, def_map, "test_cp_pit")
        db.commit()

        r0 = client.get(
            "/api/v1/chart-patterns/history",
            params={"symbol": "NSE:NIFTY50-INDEX", "timeframe": "15m", "dataset_version": "test_cp_pit", "as_of_timestamp": t0.isoformat()},
        )
        assert r0.status_code == 200
        item0 = r0.json()["items"][0]
        assert item0["status"] == "PENDING_CONFIRMATION"
        assert item0["breakout_direction"] is None
        assert item0["confirmed_at"] is None

        r1 = client.get(
            "/api/v1/chart-patterns/history",
            params={"symbol": "NSE:NIFTY50-INDEX", "timeframe": "15m", "dataset_version": "test_cp_pit", "as_of_timestamp": t1.isoformat()},
        )
        item1 = r1.json()["items"][0]
        assert item1["status"] == "CONFIRMED"
        assert item1["breakout_direction"] == "BULLISH"
    finally:
        db.query(DetectedChartPattern).filter(DetectedChartPattern.dataset_version == "test_cp_pit").delete()
        db.commit()
        db.close()
