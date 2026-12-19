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
            pattern_version=cfg.version,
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


@pytest.mark.skipif(not _pg_available(), reason="PostgreSQL database not available")
def test_default_version_101_and_bearish_neutral_invalidation_as_of() -> None:
    db = SessionLocal()
    client = TestClient(app)
    try:
        inst = db.query(Instrument).filter(Instrument.symbol == "NSE:NIFTY50-INDEX").first()
        if inst is None:
            pytest.skip("NSE:NIFTY50-INDEX not seeded")

        cfg = load_chart_patterns_config()
        assert cfg.version == "1.0.1"
        repo = ChartPatternRepository(db)
        def_map = repo.sync_definitions(cfg)

        t0 = datetime(2099, 3, 1, 4, 0, tzinfo=UTC)
        t1 = t0 + timedelta(minutes=15)
        uid_101 = "NSE:NIFTY50-INDEX:15m:RECTANGLE:1.0.1:pit_rect_bearish"
        uid_100 = "NSE:NIFTY50-INDEX:15m:RECTANGLE:1.0.0:pit_rect_old"

        pat_101 = ChartPatternResult(
            pattern_uid=uid_101,
            pattern_type="RECTANGLE",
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
            breakout_direction="BEARISH",
            retest_status="RETEST_PENDING",
            reference_boundary=100.0,   # broken lower boundary after bearish breakout
            invalidation_level=110.0,   # upper boundary after bearish breakout
            pattern_version="1.0.1",
            configuration_hash=cfg.config_hash,
            dataset_version="test_cp_pit_71",
        )
        pat_100 = ChartPatternResult(
            pattern_uid=uid_100,
            pattern_type="RECTANGLE",
            category="CONTINUATION",
            instrument="NSE:NIFTY50-INDEX",
            timeframe="15m",
            direction_hypothesis="NEUTRAL",
            status="PENDING_CONFIRMATION",
            formation_start=t0 - timedelta(hours=2),
            formation_end=t0 - timedelta(minutes=15),
            detected_at=t0,
            available_at=t0,
            reference_boundary=110.0,
            invalidation_level=100.0,
            pattern_version="1.0.0",
            configuration_hash=cfg.config_hash,
            dataset_version="test_cp_pit_71",
        )
        evs = [
            ChartLifecycleEventRecord(uid_101, "DETECTED", t0 - timedelta(minutes=15), t0, None, "PENDING_CONFIRMATION", 105.0, 110.0),
            ChartLifecycleEventRecord(uid_101, "CONFIRMED", t1 - timedelta(minutes=15), t1, "PENDING_CONFIRMATION", "CONFIRMED", 98.0, 100.0),
            ChartLifecycleEventRecord(uid_100, "DETECTED", t0 - timedelta(minutes=15), t0, None, "PENDING_CONFIRMATION", 105.0, 110.0),
        ]
        repo.persist_patterns(inst.id, "15m", [pat_101, pat_100], evs, def_map, "test_cp_pit_71")
        db.commit()

        # Default version is 1.0.1 -> only uid_101 returned, and before breakout ref=110, inv=100
        r_before = client.get(
            "/api/v1/chart-patterns/history",
            params={"symbol": "NSE:NIFTY50-INDEX", "timeframe": "15m", "dataset_version": "test_cp_pit_71", "as_of_timestamp": t0.isoformat()},
        )
        assert r_before.status_code == 200
        items_before = r_before.json()["items"]
        assert len(items_before) == 1
        assert items_before[0]["pattern_uid"] == uid_101
        assert items_before[0]["status"] == "PENDING_CONFIRMATION"
        assert items_before[0]["breakout_direction"] is None
        assert items_before[0]["reference_boundary"] == 110.0
        assert items_before[0]["invalidation_level"] == 100.0

        # Active at t0 defaults to 1.0.1 and includes pat_101 as PENDING_CONFIRMATION
        r_active = client.get(
            "/api/v1/chart-patterns/active",
            params={"symbol": "NSE:NIFTY50-INDEX", "timeframe": "15m", "as_of_timestamp": t0.isoformat()},
        )
        assert r_active.status_code == 200
        assert any(i["pattern_uid"] == uid_101 for i in r_active.json()["items"])

        # After breakout (t1): ref=100, inv=110
        r_after = client.get(
            "/api/v1/chart-patterns/history",
            params={"symbol": "NSE:NIFTY50-INDEX", "timeframe": "15m", "dataset_version": "test_cp_pit_71", "as_of_timestamp": t1.isoformat()},
        )
        item_after = r_after.json()["items"][0]
        assert item_after["status"] == "CONFIRMED"
        assert item_after["breakout_direction"] == "BEARISH"
        assert item_after["reference_boundary"] == 100.0
        assert item_after["invalidation_level"] == 110.0

        # Statistics defaults to 1.0.1 and respects as_of_timestamp
        s_t0 = client.get(
            "/api/v1/chart-patterns/statistics",
            params={"symbol": "NSE:NIFTY50-INDEX", "timeframe": "15m", "as_of_timestamp": t0.isoformat()},
        )
        assert s_t0.status_code == 200
        assert s_t0.json()["pattern_version"] == "1.0.1"
        s_future = client.get(
            "/api/v1/chart-patterns/statistics",
            params={"symbol": "NSE:NIFTY50-INDEX", "timeframe": "15m", "as_of_timestamp": (t0 - timedelta(days=36500)).isoformat()},
        )
        assert s_future.status_code == 200
        assert s_future.json()["total_detected"] == 0
    finally:
        db.query(DetectedChartPattern).filter(DetectedChartPattern.dataset_version == "test_cp_pit_71").delete()
        db.commit()
        db.close()
