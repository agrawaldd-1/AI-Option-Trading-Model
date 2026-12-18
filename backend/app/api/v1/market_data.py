from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.market_data.providers.base import (
    MarketDataProvider,
    ProviderAuthError,
    ProviderConnectionError,
    ProviderDataError,
    ProviderRateLimitError,
)
from app.market_data.providers.registry import get_market_data_provider
from app.market_data.repositories.candles import CandleRepository
from app.market_data.repositories.instruments import InstrumentRepository
from app.market_data.schemas.candle import SupportedTimeframe
from app.market_data.schemas.instrument import NormalizedInstrument
from app.market_data.services.aggregation import TargetTimeframe, persist_aggregated_timeframe
from app.market_data.services.bulk_ingestion import (
    request_bulk_cancel,
    run_resumable_options_csv_import,
)
from app.market_data.services.coverage import build_coverage_report
from app.market_data.services.data_access import HistoricalDataAccessService
from app.market_data.services.discovery import audit_all_datasets
from app.market_data.services.ingestion import (
    ConcurrentIngestionError,
    HistoricalIngestionService,
)
from app.market_data.services.legacy_import import (
    import_nse_options_csv_to_db,
    import_parquet_candles_to_db,
    validate_parquet_dataset,
)
from app.market_data.services.quality_audit import run_full_quality_audit
from app.market_data.services.trading_calendar import find_missing_trading_sessions
from app.models.data_quality_report import DataQualityReport
from app.models.ingestion_job import IngestionJob
from app.models.phase3_data import (
    DatasetInventory,
    IngestionCheckpoint,
    QuarantinedRecord,
)

router = APIRouter(prefix="/market-data", tags=["Market Data"])


def get_provider(settings: Settings = Depends(get_settings)) -> MarketDataProvider:
    return get_market_data_provider(settings)


class HistoricalIngestionRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=128)
    underlying: str = Field(default="NIFTY", min_length=1, max_length=32)
    instrument_type: Literal["INDEX", "OPTION", "FUTURES", "EQUITY"] = "INDEX"
    option_type: Literal["CE", "PE"] | None = None
    strike_price: Decimal | None = None
    expiry_date: date | None = None
    timeframe: SupportedTimeframe = "5m"
    start_date: date
    end_date: date
    data_category: str = Field(default="index_historical", max_length=64)
    include_oi: bool = False
    include_greeks: bool = False
    is_expired_option: bool = False
    dry_run: bool = False
    max_records: int | None = Field(default=None, ge=1, le=50000)

    @model_validator(mode="after")
    def validate_dates(self) -> "HistoricalIngestionRequest":
        if self.start_date > self.end_date:
            raise ValueError("start_date must be on or before end_date.")
        if (self.end_date - self.start_date).days > 31:
            raise ValueError(
                "Phase 2 bounded ingestion allows at most 31 days per request."
            )
        return self


def _handle_provider_exception(exc: Exception) -> HTTPException:
    if isinstance(exc, ProviderAuthError):
        return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))
    if isinstance(exc, ProviderRateLimitError):
        return HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))
    if isinstance(exc, ProviderConnectionError):
        return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    if isinstance(exc, ProviderDataError):
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))


@router.get("/providers")
def list_providers(settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    return {
        "active_provider": settings.MARKET_DATA_PROVIDER,
        "supported_providers": ["fyers"],
    }


@router.get("/providers/status")
def provider_status(provider: MarketDataProvider = Depends(get_provider)) -> dict[str, Any]:
    return {
        "provider": provider.name,
        "configured": provider.is_configured(),
        "websocket": provider.check_websocket_status(),
    }


@router.post("/providers/test-connection")
def test_provider_connection(
    provider: MarketDataProvider = Depends(get_provider),
) -> dict[str, Any]:
    if not provider.is_configured():
        return {
            "provider": provider.name,
            "connected": False,
            "configured": False,
            "message": "Provider credentials are not configured in .env.",
        }
    try:
        profile = provider.validate_auth()
        return {"connected": True, "configured": True, **profile}
    except Exception as exc:
        raise _handle_provider_exception(exc) from exc


@router.get("/instruments")
def list_instruments(
    underlying: str | None = None,
    instrument_type: str | None = None,
    option_type: Literal["CE", "PE"] | None = None,
    expiry_date: date | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = InstrumentRepository(db)
    items = repo.list_instruments(
        underlying=underlying,
        instrument_type=instrument_type,
        option_type=option_type,
        expiry_date=expiry_date,
        limit=limit,
        offset=offset,
    )
    return {
        "count": len(items),
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": inst.id,
                "provider": inst.provider,
                "provider_instrument_id": inst.provider_instrument_id,
                "exchange": inst.exchange,
                "underlying": inst.underlying,
                "symbol": inst.symbol,
                "instrument_type": inst.instrument_type,
                "option_type": inst.option_type,
                "strike_price": str(inst.strike_price) if inst.strike_price is not None else None,
                "expiry_date": inst.expiry_date.isoformat() if inst.expiry_date else None,
                "lot_size": inst.lot_size,
                "tick_size": str(inst.tick_size) if inst.tick_size is not None else None,
            }
            for inst in items
        ],
    }


@router.get("/instruments/expiries")
def get_expiries(
    underlying: str = "NIFTY",
    source: Literal["database", "provider"] = "database",
    db: Session = Depends(get_db),
    provider: MarketDataProvider = Depends(get_provider),
) -> dict[str, Any]:
    if source == "provider":
        try:
            res = provider.get_expiry_dates(underlying=underlying)
            return {
                "source": provider.name,
                "underlying": underlying,
                "expiries": [d.isoformat() for d in res.items],
            }
        except Exception as exc:
            raise _handle_provider_exception(exc) from exc

    repo = InstrumentRepository(db)
    expiries = repo.list_expiries(underlying=underlying)
    return {
        "source": "database",
        "underlying": underlying,
        "expiries": [d.isoformat() for d in expiries],
    }


@router.get("/instruments/expired-contracts")
def get_expired_contracts(
    underlying: str = "NIFTY",
    expiry_date: date = Query(...),
    source: Literal["database", "provider"] = "database",
    db: Session = Depends(get_db),
    provider: MarketDataProvider = Depends(get_provider),
) -> dict[str, Any]:
    if source == "provider":
        try:
            res = provider.get_expired_contracts(
                underlying=underlying, expiry_date=expiry_date
            )
            return {
                "source": provider.name,
                "underlying": underlying,
                "expiry_date": expiry_date.isoformat(),
                "count": len(res.items),
                "contracts": [c.model_dump(mode="json") for c in res.items],
            }
        except Exception as exc:
            raise _handle_provider_exception(exc) from exc

    repo = InstrumentRepository(db)
    items = repo.list_instruments(
        underlying=underlying,
        instrument_type="OPTION",
        expiry_date=expiry_date,
        limit=500,
    )
    return {
        "source": "database",
        "underlying": underlying,
        "expiry_date": expiry_date.isoformat(),
        "count": len(items),
        "contracts": [
            {
                "id": inst.id,
                "symbol": inst.symbol,
                "option_type": inst.option_type,
                "strike_price": str(inst.strike_price) if inst.strike_price is not None else None,
                "expiry_date": inst.expiry_date.isoformat() if inst.expiry_date else None,
            }
            for inst in items
        ],
    }


@router.get("/instruments/{instrument_id}")
def get_instrument_detail(
    instrument_id: int,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = InstrumentRepository(db)
    inst = repo.get_by_id(instrument_id)
    if inst is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Instrument not found.")
    return {
        "id": inst.id,
        "provider": inst.provider,
        "provider_instrument_id": inst.provider_instrument_id,
        "exchange": inst.exchange,
        "underlying": inst.underlying,
        "symbol": inst.symbol,
        "instrument_type": inst.instrument_type,
        "option_type": inst.option_type,
        "strike_price": str(inst.strike_price) if inst.strike_price is not None else None,
        "expiry_date": inst.expiry_date.isoformat() if inst.expiry_date else None,
        "lot_size": inst.lot_size,
        "tick_size": str(inst.tick_size) if inst.tick_size is not None else None,
        "metadata_source": inst.metadata_source,
    }


@router.post("/ingestion/historical", status_code=status.HTTP_201_CREATED)
def trigger_historical_ingestion(
    req: HistoricalIngestionRequest,
    db: Session = Depends(get_db),
    provider: MarketDataProvider = Depends(get_provider),
) -> dict[str, Any]:
    instrument = NormalizedInstrument(
        provider=provider.name,
        provider_instrument_id=req.symbol,
        exchange="NSE",
        underlying=req.underlying,
        symbol=req.symbol,
        instrument_type=req.instrument_type,
        option_type=req.option_type,
        strike_price=req.strike_price,
        expiry_date=req.expiry_date,
    )
    service = HistoricalIngestionService(db=db, provider=provider)
    try:
        job = service.ingest_historical_candles(
            instrument=instrument,
            timeframe=req.timeframe,
            start_date=req.start_date,
            end_date=req.end_date,
            data_category=req.data_category,
            include_oi=req.include_oi,
            include_greeks=req.include_greeks,
            is_expired_option=req.is_expired_option,
            dry_run=req.dry_run,
            max_records=req.max_records,
        )
    except ConcurrentIngestionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except Exception as exc:
        raise _handle_provider_exception(exc) from exc

    return {
        "job_id": job.id,
        "batch_id": job.batch_id,
        "status": job.status,
        "records_received": job.records_received,
        "records_inserted": job.records_inserted,
        "records_updated": job.records_updated,
        "records_rejected": job.records_rejected,
    }


class LocalImportRequest(BaseModel):
    dataset_type: Literal["parquet_index", "nse_options_csv"]
    filename: str = Field(min_length=1, max_length=128)
    symbol: str = Field(default="NSE:NIFTY50-INDEX", max_length=128)
    underlying: str = Field(default="NIFTY", max_length=32)
    timeframe: SupportedTimeframe = "5m"
    max_rows: int | None = Field(default=None, ge=1, le=2000000)


@router.get("/ingestion/local-datasets")
def list_local_datasets() -> dict[str, Any]:
    hist_dir = Path("/data/historical")
    opt_dir = Path("/data/options")
    return {
        "historical_mounted": hist_dir.exists(),
        "options_mounted": opt_dir.exists(),
        "sample_parquet": [
            validate_parquet_dataset(hist_dir / name)
            for name in ("NSEI_1d.parquet", "NSEI_5m.parquet", "INDIAVIX_1d.parquet", "INDIAVIX_5m.parquet")
            if (hist_dir / name).exists()
        ],
        "options_csv_available": (opt_dir / "nifty_options_3yr_daily.csv").exists(),
    }


@router.post("/ingestion/import-local", status_code=status.HTTP_201_CREATED)
def trigger_local_import(
    req: LocalImportRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if req.dataset_type == "parquet_index":
        path = (Path("/data/historical") / req.filename).resolve()
        if not str(path).startswith("/data/historical") or not path.exists():
            raise HTTPException(status_code=404, detail="Parquet dataset not found.")
        job = import_parquet_candles_to_db(
            db=db,
            parquet_path=path,
            symbol=req.symbol,
            underlying=req.underlying,
            timeframe=req.timeframe,
            max_rows=req.max_rows,
        )
    else:
        path = (Path("/data/options") / req.filename).resolve()
        if not str(path).startswith("/data/options") or not path.exists():
            raise HTTPException(status_code=404, detail="Options CSV dataset not found.")
        job = import_nse_options_csv_to_db(
            db=db,
            csv_path=path,
            max_rows=req.max_rows,
        )
    return {
        "job_id": job.id,
        "batch_id": job.batch_id,
        "status": job.status,
        "records_received": job.records_received,
        "records_inserted": job.records_inserted,
        "records_updated": job.records_updated,
        "records_rejected": job.records_rejected,
    }


@router.post("/inventory/audit")
def run_dataset_inventory_audit(db: Session = Depends(get_db)) -> dict[str, Any]:
    audited = audit_all_datasets(db)
    return {"total_files": len(audited), "items": audited}


@router.get("/inventory")
def get_dataset_inventory(
    category: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(DatasetInventory)
    if category:
        stmt = stmt.where(DatasetInventory.dataset_category == category)
    stmt = stmt.order_by(DatasetInventory.dataset_category.asc(), DatasetInventory.file_name.asc())
    rows = list(db.execute(stmt).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "file_name": r.file_name,
                "file_format": r.file_format,
                "dataset_category": r.dataset_category,
                "row_count": r.row_count,
                "file_size_bytes": r.file_size_bytes,
                "earliest_timestamp": r.earliest_timestamp,
                "latest_timestamp": r.latest_timestamp,
                "dataset_version": r.dataset_version,
                "checksum_sha256": r.checksum_sha256,
                "audited_at": r.audited_at.isoformat(),
            }
            for r in rows
        ],
    }


class BulkOptionsImportRequest(BaseModel):
    filename: str = Field(default="nifty_options_3yr_daily.csv", max_length=128)
    batch_id: str | None = None
    chunk_size: int = Field(default=5000, ge=100, le=25000)
    max_rows: int | None = Field(default=None, ge=1, le=2000000)


@router.post("/ingestion/bulk-options", status_code=status.HTTP_201_CREATED)
def trigger_bulk_options_import(
    req: BulkOptionsImportRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    path = (Path("/data/options") / req.filename).resolve()
    if not str(path).startswith("/data/options") or not path.exists():
        raise HTTPException(status_code=404, detail="Options CSV dataset not found.")
    ckpt = run_resumable_options_csv_import(
        db=db,
        csv_path=path,
        batch_id=req.batch_id,
        chunk_size=req.chunk_size,
        max_rows=req.max_rows,
    )
    return {
        "batch_id": ckpt.batch_id,
        "status": ckpt.status,
        "is_sample": ckpt.is_sample,
        "last_processed_row": ckpt.last_processed_row,
        "inserted_rows": ckpt.inserted_rows,
        "updated_rows": ckpt.updated_rows,
        "rejected_rows": ckpt.rejected_rows,
    }


@router.post("/ingestion/bulk-options/{batch_id}/cancel")
def cancel_bulk_options_import(
    batch_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ckpt = request_bulk_cancel(db, batch_id)
    if ckpt is None:
        raise HTTPException(status_code=404, detail="Checkpoint not found.")
    return {"batch_id": ckpt.batch_id, "status": ckpt.status, "cancel_requested": ckpt.cancel_requested}


@router.get("/ingestion/checkpoints")
def list_ingestion_checkpoints(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(
        db.execute(select(IngestionCheckpoint).order_by(IngestionCheckpoint.id.desc()).limit(25))
        .scalars()
        .all()
    )
    return {
        "count": len(rows),
        "items": [
            {
                "batch_id": c.batch_id,
                "dataset_category": c.dataset_category,
                "last_processed_row": c.last_processed_row,
                "inserted_rows": c.inserted_rows,
                "updated_rows": c.updated_rows,
                "rejected_rows": c.rejected_rows,
                "is_sample": c.is_sample,
                "status": c.status,
                "updated_at": c.updated_at.isoformat(),
            }
            for c in rows
        ],
    }


class AggregateRequest(BaseModel):
    instrument_id: int = Field(ge=1)
    target_timeframe: TargetTimeframe
    exclude_incomplete: bool = True


@router.post("/aggregate")
def aggregate_timeframe(
    req: AggregateRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return persist_aggregated_timeframe(
            db=db,
            instrument_id=req.instrument_id,
            target_tf=req.target_timeframe,
            exclude_incomplete=req.exclude_incomplete,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/quarantine")
def list_quarantined_records(
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = list(
        db.execute(select(QuarantinedRecord).order_by(QuarantinedRecord.id.desc()).limit(limit))
        .scalars()
        .all()
    )
    return {
        "count": len(rows),
        "items": [
            {
                "id": q.id,
                "batch_id": q.batch_id,
                "instrument_identifier": q.instrument_identifier,
                "timeframe": q.timeframe,
                "reason": q.reason,
                "quarantined_at": q.quarantined_at.isoformat(),
            }
            for q in rows
        ],
    }


@router.get("/calendar/missing-sessions")
def get_missing_sessions(
    instrument_id: int = Query(..., ge=1),
    timeframe: SupportedTimeframe = "1d",
    start_date: date = Query(...),
    end_date: date = Query(...),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return find_missing_trading_sessions(
        db=db,
        instrument_id=instrument_id,
        timeframe=timeframe,
        start_date=start_date,
        end_date=end_date,
    )


@router.get("/access/options")
def query_options_point_in_time(
    underlying: str = "NIFTY",
    expiry_date: date | None = None,
    strike_price: float | None = None,
    option_type: Literal["CE", "PE"] | None = None,
    as_of_timestamp: datetime | None = None,
    tradable_only: bool = False,
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    service = HistoricalDataAccessService(db)
    items = service.get_options_by_expiry_and_strike(
        underlying=underlying,
        expiry_date=expiry_date,
        strike_price=strike_price,
        option_type=option_type,
        as_of_timestamp=as_of_timestamp,
        tradable_only=tradable_only,
        limit=limit,
    )
    return {"count": len(items), "items": items}


@router.get("/quality/full-audit")
def get_full_quality_audit(db: Session = Depends(get_db)) -> dict[str, Any]:
    return run_full_quality_audit(db)


@router.get("/ingestion/jobs")
def list_ingestion_jobs(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=25, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(IngestionJob)
    if status_filter:
        stmt = stmt.where(IngestionJob.status == status_filter)
    stmt = stmt.order_by(IngestionJob.id.desc()).limit(limit).offset(offset)
    jobs = list(db.execute(stmt).scalars().all())
    return {
        "count": len(jobs),
        "items": [
            {
                "id": j.id,
                "batch_id": j.batch_id,
                "provider": j.provider,
                "data_category": j.data_category,
                "instrument_identifier": j.instrument_identifier,
                "timeframe": j.timeframe,
                "requested_from": j.requested_from.isoformat(),
                "requested_to": j.requested_to.isoformat(),
                "status": j.status,
                "records_received": j.records_received,
                "records_inserted": j.records_inserted,
                "records_updated": j.records_updated,
                "records_rejected": j.records_rejected,
                "error_message": j.error_message,
                "started_at": j.started_at.isoformat(),
                "completed_at": j.completed_at.isoformat() if j.completed_at else None,
            }
            for j in jobs
        ],
    }


@router.get("/ingestion/jobs/{job_id}")
def get_ingestion_job(job_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    job = db.get(IngestionJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ingestion job not found.")
    return {
        "id": job.id,
        "batch_id": job.batch_id,
        "provider": job.provider,
        "data_category": job.data_category,
        "instrument_identifier": job.instrument_identifier,
        "timeframe": job.timeframe,
        "requested_from": job.requested_from.isoformat(),
        "requested_to": job.requested_to.isoformat(),
        "status": job.status,
        "records_received": job.records_received,
        "records_inserted": job.records_inserted,
        "records_updated": job.records_updated,
        "records_rejected": job.records_rejected,
        "error_message": job.error_message,
        "started_at": job.started_at.isoformat(),
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
    }


@router.get("/coverage")
def get_coverage(db: Session = Depends(get_db)) -> dict[str, Any]:
    return build_coverage_report(db)


@router.get("/quality")
def list_quality_reports(
    limit: int = Query(default=25, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = (
        select(DataQualityReport)
        .order_by(DataQualityReport.id.desc())
        .limit(limit)
        .offset(offset)
    )
    reports = list(db.execute(stmt).scalars().all())
    return {
        "count": len(reports),
        "items": [
            {
                "id": r.id,
                "ingestion_job_id": r.ingestion_job_id,
                "instrument_identifier": r.instrument_identifier,
                "timeframe": r.timeframe,
                "total_records": r.total_records,
                "duplicate_count": r.duplicate_count,
                "invalid_ohlc_count": r.invalid_ohlc_count,
                "zero_volume_count": r.zero_volume_count,
                "missing_oi_count": r.missing_oi_count,
                "missing_greeks_count": r.missing_greeks_count,
                "gap_count": r.gap_count,
                "validation_status": r.validation_status,
                "created_at": r.created_at.isoformat(),
            }
            for r in reports
        ],
    }


@router.get("/candles")
def query_candles(
    instrument_id: int = Query(..., ge=1),
    timeframe: SupportedTimeframe = "5m",
    start_ts: datetime | None = None,
    end_ts: datetime | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = CandleRepository(db)
    candles = repo.query_candles(
        instrument_id=instrument_id,
        timeframe=timeframe,
        start_ts=start_ts,
        end_ts=end_ts,
        limit=limit,
        offset=offset,
    )
    return {
        "count": len(candles),
        "items": [
            {
                "id": c.id,
                "instrument_id": c.instrument_id,
                "timestamp": c.timestamp.isoformat(),
                "timeframe": c.timeframe,
                "open": str(c.open),
                "high": str(c.high),
                "low": str(c.low),
                "close": str(c.close),
                "volume": c.volume,
                "open_interest": c.open_interest,
                "implied_volatility": (
                    str(c.implied_volatility) if c.implied_volatility is not None else None
                ),
                "delta": str(c.delta) if c.delta is not None else None,
                "gamma": str(c.gamma) if c.gamma is not None else None,
                "theta": str(c.theta) if c.theta is not None else None,
                "vega": str(c.vega) if c.vega is not None else None,
                "provider": c.provider,
            }
            for c in candles
        ],
    }
