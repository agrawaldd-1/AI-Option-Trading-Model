from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.main import app
from app.models.instrument import Instrument
from app.models.market_structure import MarketZone, MarketZoneEvent
from app.repositories.phase6 import Phase6Repository
from app.services.market_structure.base import MarketZoneRecord, ZoneEventRecord
from app.services.market_structure.configuration import load_market_structure_config
from app.services.market_structure.engine import MarketStructureResult

UTC = ZoneInfo("UTC")


def _pg_available() -> bool:
    if "postgresql" not in get_settings().DATABASE_URL:
        return False
    try:
        db = SessionLocal()
        db.execute("SELECT 1" if False else __import__("sqlalchemy").text("SELECT 1"))
        db.close()
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _pg_available(), reason="PostgreSQL database not available")
def test_postgres_point_in_time_zone_touch_count_no_leakage() -> None:
    db = SessionLocal()
    client = TestClient(app)
    try:
        inst = db.query(Instrument).filter(Instrument.symbol == "NSE:NIFTY50-INDEX").first()
        if inst is None:
            pytest.skip("NSE:NIFTY50-INDEX instrument not seeded")

        cfg = load_market_structure_config()
        t0 = datetime(2099, 1, 1, 4, 0, tzinfo=UTC)
        t1 = t0 + timedelta(minutes=5)
        t2 = t0 + timedelta(minutes=10)

        z_rec = MarketZoneRecord(
            uid="DEMAND:5m:pit_test",
            zone_type="DEMAND",
            direction="BULLISH",
            zone_high=24050.0,
            zone_low=24000.0,
            origin_start_timestamp=t0 - timedelta(minutes=5),
            origin_end_timestamp=t0 - timedelta(minutes=5),
            detected_at=t0,
            confirmed_at=t0,
            available_at=t0,
            invalidation_level=24000.0,
            status="TESTED",
            touch_count=2,
            first_touch_at=t1,
            last_touch_at=t2,
        )
        evs = [
            ZoneEventRecord(z_rec.uid, "CREATED", t0 - timedelta(minutes=5), t0, None, "ACTIVE", 0.0, ["created"]),
            ZoneEventRecord(z_rec.uid, "TESTED", t1 - timedelta(minutes=5), t1, "ACTIVE", "TESTED", 0.0, ["touch 1"]),
            ZoneEventRecord(z_rec.uid, "TOUCHED", t2 - timedelta(minutes=5), t2, "TESTED", "TESTED", 0.0, ["touch 2"]),
        ]
        res = MarketStructureResult(zones=[z_rec], zone_events=evs)
        repo = Phase6Repository(db)
        repo.persist_market_structure(inst.id, "5m", res, cfg, "test_ds_pit")
        db.commit()

        r0 = client.get(
            "/api/v1/structure/zones",
            params={"symbol": "NSE:NIFTY50-INDEX", "timeframe": "5m", "structure_version": cfg.version, "as_of_timestamp": t0.isoformat()},
        )
        assert r0.status_code == 200
        z0 = [x for x in r0.json()["items"] if x["detected_at"] == t0.isoformat()]
        assert len(z0) == 1
        assert z0[0]["touch_count"] == 0
        assert z0[0]["status"] == "ACTIVE"

        r1 = client.get(
            "/api/v1/structure/zones",
            params={"symbol": "NSE:NIFTY50-INDEX", "timeframe": "5m", "structure_version": cfg.version, "as_of_timestamp": t1.isoformat()},
        )
        z1 = [x for x in r1.json()["items"] if x["detected_at"] == t0.isoformat()]
        assert z1[0]["touch_count"] == 1
        assert z1[0]["status"] == "TESTED"

        r2 = client.get(
            "/api/v1/structure/zones",
            params={"symbol": "NSE:NIFTY50-INDEX", "timeframe": "5m", "structure_version": cfg.version, "as_of_timestamp": t2.isoformat()},
        )
        z2 = [x for x in r2.json()["items"] if x["detected_at"] == t0.isoformat()]
        assert z2[0]["touch_count"] == 2
    finally:
        db.query(MarketZone).filter(MarketZone.dataset_version == "test_ds_pit").delete()
        db.commit()
        db.close()
