import uuid
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.market_data.providers.base import MarketDataProvider, ProviderFetchResult
from app.market_data.repositories.candles import CandleRepository
from app.market_data.repositories.instruments import InstrumentRepository
from app.market_data.schemas.candle import SupportedTimeframe
from app.market_data.schemas.instrument import NormalizedInstrument
from app.market_data.services.validation import validate_candles
from app.models.data_quality_report import DataQualityReport
from app.models.ingestion_job import IngestionJob
from app.models.raw_market_data import RawMarketData


class ConcurrentIngestionError(Exception):
    """Raised when an identical ingestion job is already running."""


class HistoricalIngestionService:
    """Multi-stage historical market-data ingestion pipeline."""

    def __init__(self, db: Session, provider: MarketDataProvider) -> None:
        self._db = db
        self._provider = provider
        self._instrument_repo = InstrumentRepository(db)
        self._candle_repo = CandleRepository(db)

    def _ensure_no_concurrent_job(
        self,
        symbol: str,
        timeframe: str,
    ) -> None:
        existing = self._db.execute(
            select(IngestionJob).where(
                IngestionJob.provider == self._provider.name,
                IngestionJob.instrument_identifier == symbol,
                IngestionJob.timeframe == timeframe,
                IngestionJob.status == "RUNNING",
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise ConcurrentIngestionError(
                f"Ingestion already RUNNING for {symbol} ({timeframe}) [batch={existing.batch_id}]."
            )

    def ingest_historical_candles(
        self,
        instrument: NormalizedInstrument,
        timeframe: SupportedTimeframe,
        start_date: date,
        end_date: date,
        data_category: str = "index_historical",
        include_oi: bool = False,
        include_greeks: bool = False,
        is_expired_option: bool = False,
        dry_run: bool = False,
        max_records: int | None = None,
    ) -> IngestionJob:
        self._ensure_no_concurrent_job(instrument.symbol, timeframe)

        batch_id = str(uuid.uuid4())
        job = IngestionJob(
            batch_id=batch_id,
            provider=self._provider.name,
            data_category=data_category,
            instrument_identifier=instrument.symbol,
            timeframe=timeframe,
            requested_from=start_date,
            requested_to=end_date,
            status="RUNNING",
            started_at=datetime.now(timezone.utc),
        )
        self._db.add(job)
        self._db.flush()

        try:
            if is_expired_option:
                fetch_res: ProviderFetchResult = self._provider.get_expired_historical_candles(
                    instrument=instrument,
                    timeframe=timeframe,
                    start_date=start_date,
                    end_date=end_date,
                    include_oi=include_oi,
                    include_greeks=include_greeks,
                )
            else:
                fetch_res = self._provider.get_historical_candles(
                    symbol=instrument.symbol,
                    timeframe=timeframe,
                    start_date=start_date,
                    end_date=end_date,
                    include_oi=include_oi,
                )

            candles = fetch_res.items
            if max_records is not None and max_records > 0:
                candles = candles[:max_records]

            job.records_received = len(candles)

            # Persist immutable raw provider response
            if not dry_run:
                raw_record = RawMarketData(
                    provider=self._provider.name,
                    endpoint=fetch_res.endpoint,
                    instrument_identifier=instrument.symbol,
                    request_parameters=fetch_res.request_parameters,
                    response_payload=fetch_res.raw_payload,
                    request_timestamp=fetch_res.request_timestamp or datetime.now(timezone.utc),
                    received_timestamp=fetch_res.received_timestamp or datetime.now(timezone.utc),
                    ingestion_batch_id=batch_id,
                )
                self._db.add(raw_record)

            validation = validate_candles(candles)
            job.records_rejected = len(validation.rejected_records)

            if not dry_run:
                db_inst = self._instrument_repo.upsert_instrument(instrument)
                inserted, updated = self._candle_repo.upsert_candles(
                    instrument_id=db_inst.id,
                    candles=validation.valid_candles,
                )
                job.records_inserted = inserted
                job.records_updated = updated

                quality = DataQualityReport(
                    ingestion_job_id=job.id,
                    instrument_identifier=instrument.symbol,
                    timeframe=timeframe,
                    total_records=validation.total_records,
                    duplicate_count=validation.duplicate_count,
                    missing_timestamp_count=validation.missing_timestamp_count,
                    invalid_ohlc_count=validation.invalid_ohlc_count,
                    zero_volume_count=validation.zero_volume_count,
                    missing_oi_count=validation.missing_oi_count,
                    missing_greeks_count=validation.missing_greeks_count,
                    gap_count=validation.gap_count,
                    validation_status=validation.validation_status,
                    report_details={
                        "rejected_records": validation.rejected_records[:50],
                        "outlier_flags": validation.outlier_flags[:50],
                    },
                )
                self._db.add(quality)

            job.status = "DRY_RUN" if dry_run else "COMPLETED"
            job.completed_at = datetime.now(timezone.utc)
            self._db.commit()
            self._db.refresh(job)
            return job

        except Exception as exc:
            job.status = "FAILED"
            job.error_message = str(exc)
            job.completed_at = datetime.now(timezone.utc)
            self._db.commit()
            self._db.refresh(job)
            raise
