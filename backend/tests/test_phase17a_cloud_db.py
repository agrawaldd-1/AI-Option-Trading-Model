from datetime import datetime, timedelta, timezone

from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import Settings
from app.db.session import build_connect_args
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.services.cloud_db import bootstrap_cloud_operational_db, check_db_capacity_guard
from tests.test_phase14_fyers_live import TestSessionLocal


def test_cloud_tls_connect_args():
    s_cloud = Settings(
        APP_ENV="production",
        DEBUG=False,
        SECRET_KEY="a" * 32,
        RISK_OPERATOR_API_KEY="b" * 24,
        FYERS_TOKEN_ENCRYPTION_KEY="c" * 32,
        DB_PROFILE="CLOUD_OPERATIONAL",
        DATABASE_URL="postgresql+psycopg://u:p@ep-cool-host.us-east-2.aws.neon.tech/neondb",
    )
    args = build_connect_args(s_cloud)
    assert args.get("sslmode") == "require"
    assert args.get("connect_timeout") == 10

    s_local = Settings(APP_ENV="development", DATABASE_URL="postgresql+psycopg://u:p@localhost:5432/db")
    assert "sslmode" not in build_connect_args(s_local)


def test_bootstrap_cloud_operational_db_and_capacity_guard():
    db = TestSessionLocal()
    try:
        inst = db.query(Instrument).filter(Instrument.symbol == "NSE:NIFTY50-INDEX").first()
        if inst is None:
            inst = Instrument(
                provider="fyers",
                provider_instrument_id="NSE:NIFTY50-INDEX",
                exchange="NSE",
                underlying="NIFTY",
                symbol="NSE:NIFTY50-INDEX",
                instrument_type="INDEX",
                lot_size=1,
                tick_size=0.05,
                metadata_source="TEST",
            )
            db.add(inst)
            db.commit()
            db.refresh(inst)

        ts0 = datetime(2026, 10, 1, 3, 45, tzinfo=timezone.utc)
        for k in range(5):
            ts = ts0 + timedelta(minutes=5 * k)
            db.execute(
                pg_insert(MarketCandle)
                .values(
                    instrument_id=inst.id,
                    timeframe="5m",
                    timestamp=ts,
                    available_at=ts + timedelta(minutes=5),
                    open=24500.0,
                    high=24510.0,
                    low=24490.0,
                    close=24505.0,
                    volume=1000,
                    quality_status="VALID",
                    provider="fyers",
                    source_version="TEST_V1",
                )
                .on_conflict_do_nothing(constraint="uq_market_candles_inst_tf_ts_prov")
            )
        db.commit()

        # Idempotent bootstrap onto same/target session verifies zero duplicate errors
        res = bootstrap_cloud_operational_db(db, db, limits={"5m": 5})
        assert res["copied_candles"] == 0  # already present, idempotent

        s = Settings(DB_STORAGE_WARN_MB=800.0, DB_STORAGE_CRITICAL_MB=920.0)
        assert check_db_capacity_guard(db, s, size_mb_override=150.0)["allow_writes"] is True
        assert check_db_capacity_guard(db, s, size_mb_override=850.0)["status"] == "WARNING"
        crit = check_db_capacity_guard(db, s, size_mb_override=950.0)
        assert crit["status"] == "CRITICAL"
        assert crit["allow_writes"] is False
    finally:
        db.close()
