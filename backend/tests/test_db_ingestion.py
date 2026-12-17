from datetime import date, datetime, timezone
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import delete, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.db.session import SessionLocal
from app.market_data.providers.fyers.client import FyersProvider
from app.market_data.schemas.instrument import NormalizedInstrument
from app.market_data.services.coverage import build_coverage_report
from app.market_data.services.ingestion import HistoricalIngestionService
from app.models.data_quality_report import DataQualityReport
from app.models.ingestion_job import IngestionJob
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.raw_market_data import RawMarketData


def test_idempotent_ingestion_and_coverage_against_postgres() -> None:
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        db.close()
        pytest.skip("PostgreSQL not reachable in this environment")

    test_symbol = "NSE:NIFTY_TEST_IDEMPOTENT"
    try:
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "s": "ok",
                    "candles": [
                        [1764215100, 24100.0, 24120.0, 24095.0, 24115.0, 1000],
                        [1764215400, 24115.0, 24130.0, 24110.0, 24125.0, 1200],
                    ],
                },
            )

        provider = FyersProvider(
            Settings(FYERS_CLIENT_ID="TEST", FYERS_ACCESS_TOKEN="TOK"),
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        )
        inst = NormalizedInstrument(
            provider="fyers",
            provider_instrument_id=test_symbol,
            exchange="NSE",
            underlying="NIFTY",
            symbol=test_symbol,
            instrument_type="INDEX",
        )
        service = HistoricalIngestionService(db=db, provider=provider)

        job1 = service.ingest_historical_candles(
            instrument=inst,
            timeframe="5m",
            start_date=date(2025, 11, 27),
            end_date=date(2025, 11, 27),
        )
        assert job1.status == "COMPLETED"
        assert job1.records_inserted == 2
        assert job1.records_updated == 0

        # Re-run identical ingestion -> must be idempotent (0 inserted, 2 updated)
        job2 = service.ingest_historical_candles(
            instrument=inst,
            timeframe="5m",
            start_date=date(2025, 11, 27),
            end_date=date(2025, 11, 27),
        )
        assert job2.status == "COMPLETED"
        assert job2.records_inserted == 0
        assert job2.records_updated == 2

        cov = build_coverage_report(db)
        assert cov["summary"]["total_candles"] >= 2
    finally:
        # Clean up test records
        inst_row = db.query(Instrument).filter(Instrument.symbol == test_symbol).first()
        if inst_row:
            db.execute(delete(MarketCandle).where(MarketCandle.instrument_id == inst_row.id))
            db.execute(delete(Instrument).where(Instrument.id == inst_row.id))
        db.execute(
            delete(DataQualityReport).where(
                DataQualityReport.instrument_identifier == test_symbol
            )
        )
        db.execute(
            delete(IngestionJob).where(IngestionJob.instrument_identifier == test_symbol)
        )
        db.execute(
            delete(RawMarketData).where(RawMarketData.instrument_identifier == test_symbol)
        )
        db.commit()
        db.close()
