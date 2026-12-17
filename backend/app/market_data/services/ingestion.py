import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.market_data.providers.base import MarketDataProvider, ProviderFetchResult
from app.market_data.repositories.candles import CandleRepository
from app.market_data.repositories.instruments import InstrumentRepository
from app.market_data.schemas.candle import SupportedTimeframe
from app.market_data.schemas.instrument import NormalizedInstrument
from app.market_data.services.validation import ValidationPolicy, validate_candles
from app.models.data_quality_report import DataQualityReport
from app.models.ingestion_job import IngestionJob
from app.models.raw_market_data import RawMarketData


class ConcurrentIngestionError(Exception):
    """Raised when an identical ingestion job is already running."""


def recover_stale_running_jobs(db: Session, max_age_minutes: int = 30) -> int:
    """Mark stale RUNNING ingestion jobs older than max_age_minutes as FAILED."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)
    stmt = (
        update(IngestionJob)
        .where(IngestionJob.status == "RUNNING", IngestionJob.started_at < cutoff)
        .values(
            status="FAILED",
            error_message=f"Recovered stale RUNNING job older than {max_age_minutes}m",
            completed_at=datetime.now(timezone.utc),
        )
    )
    res = db.execute(stmt)
    db.commit()
    return int(res.rowcount or 0)


class HistoricalIngestionService:
    """Multi-stage historical market-data ingestion pipeline with atomic concurrency control."""

    def __init__(self, db: Session, provider: MarketDataProvider) -> None:
        self._db = db
        self._provider = provider
        self._instrument_repo = InstrumentRepository(db)
        self._candle_repo = CandleRepository(db)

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
        validation_policy: ValidationPolicy = "strict_ohlc",
    ) -> IngestionJob:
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
        try:
            # Atomic concurrency guard enforced by PostgreSQL partial unique index
            self._db.commit()
            self._db.refresh(job)
        except IntegrityError as exc:
            self._db.rollback()
            raise ConcurrentIngestionError(
                f"Ingestion already RUNNING for {instrument.symbol} ({timeframe})."
            ) from exc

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

            all_candles = fetch_res.items
            total_received = len(all_candles)
            truncated = False

            if max_records is not None and max_records > 0 and total_received > max_records:
                candles = all_candles[:max_records]
                truncated = True
            else:
                candles = all_candles

            job.records_received = total_received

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

            validation = validate_candles(
                candles,
                policy=validation_policy,
                requested_from=start_date,
                requested_to=end_date,
            )
            job.records_rejected = len(validation.rejected_records)

            if not dry_run and candles:
                db_inst = self._instrument_repo.upsert_instrument(instrument)
                inserted, updated = self._candle_repo.upsert_candles(
                    instrument_id=db_inst.id,
                    candles=validation.valid_candles,
                )
                job.records_inserted = inserted
                job.records_updated = updated

            if not dry_run:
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
                        "truncated": truncated,
                        "processed_count": len(candles),
                        "eod_settlement_only_count": validation.eod_settlement_only_count,
                        "out_of_session_count": validation.out_of_session_count,
                        "out_of_range_count": validation.out_of_range_count,
                        "conflicting_duplicate_count": validation.conflicting_duplicate_count,
                        "missing_iv_count": validation.missing_iv_count,
                        "missing_delta_count": validation.missing_delta_count,
                        "missing_gamma_count": validation.missing_gamma_count,
                        "missing_theta_count": validation.missing_theta_count,
                        "missing_vega_count": validation.missing_vega_count,
                        "rejected_records": validation.rejected_records[:50],
                        "outlier_flags": validation.outlier_flags[:50],
                    },
                )
                self._db.add(quality)

            if total_received == 0:
                job.status = "NO_DATA"
            elif truncated:
                job.status = "DRY_RUN_TRUNCATED" if dry_run else "TRUNCATED"
            else:
                job.status = "DRY_RUN" if dry_run else "COMPLETED"

            job.completed_at = datetime.now(timezone.utc)
            self._db.commit()
            self._db.refresh(job)
            return job

        except Exception as exc:
            self._db.rollback()
            persisted_job = self._db.get(IngestionJob, job.id)
            if persisted_job is not None:
                persisted_job.status = "FAILED"
                persisted_job.error_message = str(exc)
                persisted_job.completed_at = datetime.now(timezone.utc)
                self._db.commit()
                self._db.refresh(persisted_job)
            raise
