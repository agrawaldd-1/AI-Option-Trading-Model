import csv
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.market_data.repositories.candles import CandleRepository
from app.market_data.repositories.instruments import InstrumentRepository
from app.market_data.schemas.candle import NormalizedCandle, SupportedTimeframe
from app.market_data.schemas.instrument import NormalizedInstrument
from app.market_data.services.normalization import ensure_utc, to_ist
from app.market_data.services.validation import validate_candles
from app.models.data_quality_report import DataQualityReport
from app.models.ingestion_job import IngestionJob
from app.models.phase3_data import QuarantinedRecord


def profile_nse_options_csv(csv_path: Path) -> dict[str, Any]:
    """Profile the local NSE F&O daily EOD CSV without modifying source files."""
    if not csv_path.exists():
        raise FileNotFoundError(f"Dataset not found: {csv_path}")

    total_rows = 0
    ce_rows = 0
    pe_rows = 0
    zero_volume_rows = 0
    zero_ohlc_rows = 0
    missing_oi_rows = 0
    trading_days: set[str] = set()
    expiries: set[str] = set()
    strikes: set[str] = set()

    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        columns = reader.fieldnames or []
        for row in reader:
            total_rows += 1
            trading_days.add(row["trade_date"])
            expiries.add(row["expiry_date"])
            strikes.add(row["strike_price"])

            opt_type = row["option_type"].strip().upper()
            if opt_type == "CE":
                ce_rows += 1
            elif opt_type == "PE":
                pe_rows += 1

            vol = int(float(row["volume_qty"] or 0))
            if vol == 0:
                zero_volume_rows += 1

            if (
                float(row["open"] or 0) == 0.0
                and float(row["high"] or 0) == 0.0
                and float(row["low"] or 0) == 0.0
            ):
                zero_ohlc_rows += 1

            if row["open_interest"] in ("", None):
                missing_oi_rows += 1

    sorted_days = sorted(trading_days)
    return {
        "source_file": str(csv_path.name),
        "granularity": "daily_eod_ohlc_volume_oi",
        "columns": columns,
        "total_rows": total_rows,
        "trading_days": len(trading_days),
        "earliest_date": sorted_days[0] if sorted_days else None,
        "latest_date": sorted_days[-1] if sorted_days else None,
        "unique_expiries": len(expiries),
        "unique_strikes": len(strikes),
        "ce_rows": ce_rows,
        "pe_rows": pe_rows,
        "zero_volume_rows": zero_volume_rows,
        "zero_volume_pct": round((zero_volume_rows / total_rows) * 100.0, 2) if total_rows else 0.0,
        "zero_ohl_rows": zero_ohlc_rows,
        "missing_oi_rows": missing_oi_rows,
        "intraday_candles_available": False,
        "bid_ask_available": False,
        "iv_greeks_available": False,
    }


def validate_parquet_dataset(parquet_path: Path) -> dict[str, Any]:
    """Inspect Parquet schema, row count, and timestamp coverage without modifying source."""
    import pyarrow.parquet as pq

    if not parquet_path.exists():
        raise FileNotFoundError(f"Parquet file not found: {parquet_path}")

    table = pq.read_table(parquet_path)
    cols = table.column_names
    rows = table.num_rows
    ts_col = next(
        (c for c in cols if c.lower() in ("timestamp", "datetime", "date", "trade_date", "end_time")),
        None,
    )
    earliest = None
    latest = None
    if ts_col and rows > 0:
        ts_vals = table[ts_col].to_pylist()
        earliest = str(min(ts_vals))
        latest = str(max(ts_vals))

    return {
        "file": parquet_path.name,
        "columns": cols,
        "row_count": rows,
        "timestamp_column": ts_col,
        "earliest": earliest,
        "latest": latest,
    }


def _parse_parquet_ts(val: Any) -> datetime:
    if isinstance(val, datetime):
        return ensure_utc(val, source_tz="Asia/Kolkata")
    if isinstance(val, date):
        return ensure_utc(datetime(val.year, val.month, val.day, 15, 30), source_tz="Asia/Kolkata")
    dt = datetime.fromisoformat(str(val))
    return ensure_utc(dt, source_tz="Asia/Kolkata")


def import_parquet_candles_to_db(
    db: Session,
    parquet_path: Path,
    symbol: str,
    underlying: str,
    timeframe: SupportedTimeframe,
    instrument_type: str = "INDEX",
    chunk_size: int = 2000,
    max_rows: int | None = None,
) -> IngestionJob:
    """Import historical index/VIX/stock Parquet candles into PostgreSQL idempotently."""
    import pyarrow.parquet as pq

    if not parquet_path.exists():
        raise FileNotFoundError(f"Parquet file not found: {parquet_path}")

    table = pq.read_table(parquet_path)
    cols_lower = {c.lower(): c for c in table.column_names}
    ts_col = (
        cols_lower.get("timestamp")
        or cols_lower.get("datetime")
        or cols_lower.get("date")
        or cols_lower.get("end_time")
    )
    if not ts_col:
        raise ValueError(f"No timestamp/date column found in {parquet_path.name}")

    rows_dict = table.to_pylist()
    if max_rows is not None and max_rows > 0:
        rows_dict = rows_dict[:max_rows]

    batch_id = str(uuid.uuid4())
    candles: list[NormalizedCandle] = []
    malformed_quarantined: list[dict[str, Any]] = []
    bar_shift = timedelta(minutes=5) if (ts_col.lower() == "end_time" and timeframe == "5m") else timedelta(0)

    for row in rows_dict:
        try:
            ts = _parse_parquet_ts(row[ts_col]) - bar_shift
            ist_dt = to_ist(ts)
            if ist_dt.second != 0 or (timeframe == "5m" and ist_dt.minute % 5 != 0):
                malformed_quarantined.append({"reason": "unaligned_timestamp", "row": {k: str(v) for k, v in row.items()}})
                continue

            o = Decimal(str(row[cols_lower["open"]]))
            h = Decimal(str(row[cols_lower["high"]]))
            l = Decimal(str(row[cols_lower["low"]]))
            c = Decimal(str(row[cols_lower["close"]]))
            vol_col = cols_lower.get("volume") or cols_lower.get("volume_qty")
            raw_vol = row[vol_col] if vol_col else 0
            vol = int(float(raw_vol)) if raw_vol is not None else 0
            if vol < 0:
                malformed_quarantined.append({"reason": "negative_volume", "row": {k: str(v) for k, v in row.items()}})
                continue

            is_reg_col = cols_lower.get("is_regular_session")
            is_regular = bool(row[is_reg_col]) if is_reg_col and row[is_reg_col] is not None else True

            candles.append(
                NormalizedCandle(
                    provider="local_parquet",
                    symbol=symbol,
                    timeframe=timeframe,
                    timestamp=ts,
                    open=o,
                    high=h,
                    low=l,
                    close=c,
                    volume=vol,
                    open_interest=None,  # Preserve missing OI as NULL
                    source_version=parquet_path.name,
                    quality_status="VALID" if is_regular else "SUSPICIOUS",
                    tradability_status="TRADED" if vol > 0 else "NO_TRADES",
                )
            )
        except (ValueError, KeyError, TypeError, InvalidOperation):
            malformed_quarantined.append({"reason": "malformed_row", "row": {k: str(v) for k, v in row.items()}})

    start_d = min(c.timestamp.date() for c in candles) if candles else date.today()
    end_d = max(c.timestamp.date() for c in candles) if candles else date.today()

    job = IngestionJob(
        batch_id=batch_id,
        provider="local_parquet",
        data_category="local_parquet_import",
        instrument_identifier=symbol,
        timeframe=timeframe,
        requested_from=start_d,
        requested_to=end_d,
        status="RUNNING",
        records_received=len(rows_dict),
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    try:
        validation = validate_candles(candles, policy="strict_ohlc")
        inst_repo = InstrumentRepository(db)
        candle_repo = CandleRepository(db)
        db_inst = inst_repo.upsert_instrument(
            NormalizedInstrument(
                provider="local_parquet",
                provider_instrument_id=symbol,
                exchange="NSE",
                underlying=underlying,
                symbol=symbol,
                instrument_type=instrument_type,  # type: ignore[arg-type]
                metadata_source=parquet_path.name,
            )
        )

        total_ins, total_upd = candle_repo.upsert_candles(
            db_inst.id, validation.valid_candles, batch_size=chunk_size
        )

        for item in malformed_quarantined[:500]:
            db.add(
                QuarantinedRecord(
                    batch_id=batch_id,
                    source_name=parquet_path.name,
                    instrument_identifier=symbol,
                    timeframe=timeframe,
                    reason=item["reason"],
                    raw_row=item["row"],
                )
            )
        for rej in validation.rejected_records[:500]:
            db.add(
                QuarantinedRecord(
                    batch_id=batch_id,
                    source_name=parquet_path.name,
                    instrument_identifier=symbol,
                    timeframe=timeframe,
                    reason=rej["reason"],
                    raw_row=rej,
                )
            )

        job.records_inserted = total_ins
        job.records_updated = total_upd
        job.records_rejected = len(validation.rejected_records) + len(malformed_quarantined)
        job.status = "SAMPLE_COMPLETED" if (max_rows is not None and max_rows > 0) else "COMPLETED"
        job.completed_at = datetime.now(timezone.utc)

        db.add(
            DataQualityReport(
                ingestion_job_id=job.id,
                instrument_identifier=symbol,
                timeframe=timeframe,
                total_records=len(rows_dict),
                duplicate_count=validation.duplicate_count,
                missing_timestamp_count=validation.missing_timestamp_count,
                invalid_ohlc_count=validation.invalid_ohlc_count,
                zero_volume_count=validation.zero_volume_count,
                missing_oi_count=validation.missing_oi_count,
                missing_greeks_count=validation.missing_greeks_count,
                gap_count=validation.gap_count,
                validation_status=validation.validation_status,
                report_details={
                    "source_file": parquet_path.name,
                    "malformed_count": len(malformed_quarantined),
                    "out_of_session_count": validation.out_of_session_count,
                },
            )
        )
        db.commit()
        db.refresh(job)
        return job
    except Exception as exc:
        db.rollback()
        persisted = db.get(IngestionJob, job.id)
        if persisted:
            persisted.status = "FAILED"
            persisted.error_message = str(exc)
            persisted.completed_at = datetime.now(timezone.utc)
            db.commit()
        raise


def import_nse_options_csv_to_db(
    db: Session,
    csv_path: Path,
    max_rows: int | None = None,
    chunk_size: int = 5000,
) -> IngestionJob:
    """Delegate NSE options CSV import to resumable bulk_ingestion with dynamic tracking."""
    from app.market_data.services.bulk_ingestion import run_resumable_options_csv_import

    ckpt = run_resumable_options_csv_import(
        db=db,
        csv_path=csv_path,
        chunk_size=chunk_size,
        max_rows=max_rows,
    )
    job = IngestionJob(
        batch_id=ckpt.batch_id,
        provider="nse_bhavcopy",
        data_category="daily_options_eod",
        instrument_identifier="NIFTY_OPTIONS_EOD",
        timeframe="1d",
        requested_from=date(2023, 12, 18),
        requested_to=date(2026, 12, 16),
        status=ckpt.status,
        records_received=ckpt.last_processed_row,
        records_inserted=ckpt.inserted_rows,
        records_updated=ckpt.updated_rows,
        records_rejected=ckpt.rejected_rows,
        started_at=datetime.now(timezone.utc),
        completed_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def reconcile_non_regular_sessions(
    db: Session,
    historical_dir: Path = Path("/data/historical"),
) -> dict[str, Any]:
    """
    Targeted reconciliation: mark already-imported non-regular 5m candles
    (is_regular_session == False) as SUSPICIOUS without reimporting 7M+ rows.
    """
    from sqlalchemy import update
    from app.market_data.services.aggregation import persist_aggregated_timeframe
    from app.models.market_candle import MarketCandle

    inst_repo = InstrumentRepository(db)
    targets = [
        ("NSEI_5m.parquet", "NSE:NIFTY50-INDEX"),
        ("INDIAVIX_5m.parquet", "NSE:INDIAVIX"),
    ]
    summary: dict[str, Any] = {}

    for fname, symbol in targets:
        p = historical_dir / fname
        if not p.exists():
            continue
        inst = inst_repo.get_by_symbol("local_parquet", symbol)
        if inst is None:
            continue

        import pyarrow.parquet as pq

        table = pq.read_table(p)
        cols = {c.lower(): c for c in table.column_names}
        if "is_regular_session" not in cols or "end_time" not in cols:
            continue

        non_reg_ts: list[datetime] = []
        for row in table.to_pylist():
            if row[cols["is_regular_session"]] is False:
                ts = _parse_parquet_ts(row[cols["end_time"]]) - timedelta(minutes=5)
                non_reg_ts.append(ts)

        updated_rows = 0
        if non_reg_ts:
            res = db.execute(
                update(MarketCandle)
                .where(
                    MarketCandle.instrument_id == inst.id,
                    MarketCandle.timeframe == "5m",
                    MarketCandle.timestamp.in_(non_reg_ts),
                    MarketCandle.quality_status != "SUSPICIOUS",
                )
                .values(quality_status="SUSPICIOUS")
            )
            updated_rows = int(res.rowcount or 0)
            db.commit()

        agg_15 = persist_aggregated_timeframe(db, inst.id, "15m", exclude_incomplete=True)
        agg_1h = persist_aggregated_timeframe(db, inst.id, "1h", exclude_incomplete=True)
        summary[symbol] = {
            "non_regular_5m_found": len(non_reg_ts),
            "marked_suspicious": updated_rows,
            "reagg_15m": agg_15,
            "reagg_1h": agg_1h,
        }

    return summary
