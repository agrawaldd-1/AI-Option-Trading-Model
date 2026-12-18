import csv
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from sqlalchemy.orm import Session

from app.market_data.repositories.candles import CandleRepository
from app.market_data.repositories.instruments import InstrumentRepository
from app.market_data.schemas.candle import NormalizedCandle, SupportedTimeframe
from app.market_data.schemas.instrument import NormalizedInstrument
from app.market_data.services.normalization import ensure_utc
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
    if not parquet_path.exists():
        raise FileNotFoundError(f"Parquet file not found: {parquet_path}")

    table = pq.read_table(parquet_path)
    cols = table.column_names
    rows = table.num_rows
    ts_col = next((c for c in cols if c.lower() in ("timestamp", "datetime", "date", "trade_date", "end_time")), None)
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
        return ensure_utc(datetime(val.year, val.month, val.day, 9, 15), source_tz="Asia/Kolkata")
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
    """Import historical index/VIX Parquet candles into PostgreSQL idempotently."""
    if not parquet_path.exists():
        raise FileNotFoundError(f"Parquet file not found: {parquet_path}")

    table = pq.read_table(parquet_path)
    cols_lower = {c.lower(): c for c in table.column_names}
    ts_col = cols_lower.get("timestamp") or cols_lower.get("datetime") or cols_lower.get("date") or cols_lower.get("end_time")
    if not ts_col:
        raise ValueError(f"No timestamp/date column found in {parquet_path.name}")

    rows_dict = table.to_pylist()
    if max_rows is not None and max_rows > 0:
        rows_dict = rows_dict[:max_rows]

    candles: list[NormalizedCandle] = []
    bar_shift = timedelta(minutes=5) if (ts_col == "end_time" and timeframe == "5m") else timedelta(0)
    for row in rows_dict:
        ts = _parse_parquet_ts(row[ts_col]) - bar_shift
        o = Decimal(str(row[cols_lower["open"]]))
        h = Decimal(str(row[cols_lower["high"]]))
        l = Decimal(str(row[cols_lower["low"]]))
        c = Decimal(str(row[cols_lower["close"]]))
        vol_col = cols_lower.get("volume") or cols_lower.get("volume_qty")
        vol = int(float(row[vol_col] or 0)) if vol_col else 0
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
                volume=max(vol, 0),
                source_version=parquet_path.name,
            )
        )

    batch_id = str(uuid.uuid4())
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
        records_received=len(candles),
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

        total_ins = 0
        total_upd = 0
        for i in range(0, len(validation.valid_candles), chunk_size):
            batch = validation.valid_candles[i : i + chunk_size]
            ins, upd = candle_repo.upsert_candles(db_inst.id, batch)
            total_ins += ins
            total_upd += upd

        job.records_inserted = total_ins
        job.records_updated = total_upd
        job.records_rejected = len(validation.rejected_records)
        job.status = "SAMPLE_COMPLETED" if (max_rows is not None and max_rows > 0) else "COMPLETED"
        job.completed_at = datetime.now(timezone.utc)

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

        db.add(
            DataQualityReport(
                ingestion_job_id=job.id,
                instrument_identifier=symbol,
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
                    "source_file": parquet_path.name,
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
    chunk_size: int = 1000,
) -> IngestionJob:
    """Import NSE Bhavcopy daily EOD CE/PE options CSV using daily_options_eod policy."""
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    batch_id = str(uuid.uuid4())
    job = IngestionJob(
        batch_id=batch_id,
        provider="nse_bhavcopy",
        data_category="daily_options_eod",
        instrument_identifier="NIFTY_OPTIONS_EOD",
        timeframe="1d",
        requested_from=date(2023, 12, 18),
        requested_to=date(2026, 12, 16),
        status="RUNNING",
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    try:
        inst_repo = InstrumentRepository(db)
        candle_repo = CandleRepository(db)
        inst_cache: dict[str, int] = {}

        total_rows = 0
        total_ins = 0
        total_upd = 0
        total_rej = 0
        zero_vol_total = 0
        eod_settle_total = 0

        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            grouped: dict[int, list[NormalizedCandle]] = {}

            for row in reader:
                if max_rows is not None and total_rows >= max_rows:
                    break
                total_rows += 1

                trade_d = date.fromisoformat(row["trade_date"])
                expiry_d = date.fromisoformat(row["expiry_date"])
                strike = Decimal(str(row["strike_price"]))
                opt_type = row["option_type"].strip().upper()
                underlying = row["symbol"].strip().upper()
                contract_sym = f"{underlying}_{expiry_d.isoformat()}_{strike}_{opt_type}"

                if contract_sym not in inst_cache:
                    db_inst = inst_repo.upsert_instrument(
                        NormalizedInstrument(
                            provider="nse_bhavcopy",
                            provider_instrument_id=contract_sym,
                            exchange="NSE",
                            underlying=underlying,
                            symbol=contract_sym,
                            instrument_type="OPTION",
                            option_type=opt_type,  # type: ignore[arg-type]
                            strike_price=strike,
                            expiry_date=expiry_d,
                            metadata_source=csv_path.name,
                        )
                    )
                    inst_cache[contract_sym] = db_inst.id

                inst_id = inst_cache[contract_sym]
                ts = ensure_utc(datetime(trade_d.year, trade_d.month, trade_d.day, 15, 30), "Asia/Kolkata")
                close_val = Decimal(str(row["close"])) if Decimal(str(row["close"])) > 0 else Decimal(str(row["settle_price"] or 0))
                candle = NormalizedCandle(
                    provider="nse_bhavcopy",
                    symbol=contract_sym,
                    timeframe="1d",
                    timestamp=ts,
                    open=Decimal(str(row["open"])),
                    high=Decimal(str(row["high"])),
                    low=Decimal(str(row["low"])),
                    close=close_val,
                    volume=max(int(float(row["volume_qty"] or 0)), 0),
                    open_interest=max(int(float(row["open_interest"] or 0)), 0),
                    source_version=csv_path.name,
                )

                val = validate_candles([candle], policy="daily_options_eod")
                zero_vol_total += val.zero_volume_count
                eod_settle_total += val.eod_settlement_only_count
                if val.valid_candles:
                    grouped.setdefault(inst_id, []).append(val.valid_candles[0])
                else:
                    total_rej += 1

                if total_rows % chunk_size == 0:
                    for cid, c_list in grouped.items():
                        ins, upd = candle_repo.upsert_candles(cid, c_list)
                        total_ins += ins
                        total_upd += upd
                    grouped.clear()
                    db.commit()

            for cid, c_list in grouped.items():
                ins, upd = candle_repo.upsert_candles(cid, c_list)
                total_ins += ins
                total_upd += upd

        job.records_received = total_rows
        job.records_inserted = total_ins
        job.records_updated = total_upd
        job.records_rejected = total_rej
        job.status = "COMPLETED"
        job.completed_at = datetime.now(timezone.utc)

        db.add(
            DataQualityReport(
                ingestion_job_id=job.id,
                instrument_identifier="NIFTY_OPTIONS_EOD",
                timeframe="1d",
                total_records=total_rows,
                duplicate_count=0,
                missing_timestamp_count=0,
                invalid_ohlc_count=total_rej,
                zero_volume_count=zero_vol_total,
                missing_oi_count=0,
                missing_greeks_count=total_rows,
                gap_count=0,
                validation_status="VALID" if total_rej == 0 else "INCOMPLETE",
                report_details={
                    "source_file": csv_path.name,
                    "eod_settlement_only_count": eod_settle_total,
                    "policy": "daily_options_eod",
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
