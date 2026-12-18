import csv
import hashlib
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import literal_column, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.market_data.repositories.candles import CandleRepository
from app.market_data.schemas.candle import NormalizedCandle
from app.market_data.services.ingestion import ConcurrentIngestionError
from app.market_data.services.normalization import ensure_utc
from app.market_data.services.validation import is_valid_eod_settlement_row, is_valid_ohlc
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.phase3_data import (
    DatasetInventory,
    IngestionCheckpoint,
    QuarantinedRecord,
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def request_bulk_cancel(db: Session, batch_id: str) -> IngestionCheckpoint | None:
    ckpt = db.execute(
        select(IngestionCheckpoint).where(IngestionCheckpoint.batch_id == batch_id)
    ).scalar_one_or_none()
    if ckpt and ckpt.status == "RUNNING":
        ckpt.cancel_requested = True
        db.commit()
        db.refresh(ckpt)
    return ckpt


def run_resumable_options_csv_import(
    db: Session,
    csv_path: Path,
    batch_id: str | None = None,
    chunk_size: int = 5000,
    max_rows: int | None = None,
) -> IngestionCheckpoint:
    """Chunked, resumable, checksum-verified, concurrent-safe importer for NSE daily EOD options CSV."""
    if not csv_path.exists():
        raise FileNotFoundError(f"Options CSV not found: {csv_path}")

    current_checksum = _sha256_file(csv_path)
    is_sample = max_rows is not None and max_rows > 0
    ckpt: IngestionCheckpoint | None = None

    if batch_id:
        ckpt = db.execute(
            select(IngestionCheckpoint).where(IngestionCheckpoint.batch_id == batch_id)
        ).scalar_one_or_none()
        if ckpt and ckpt.status == "RUNNING":
            raise ConcurrentIngestionError(f"Batch {batch_id} is already RUNNING.")
        if ckpt and ckpt.source_checksum_sha256 and ckpt.source_checksum_sha256 != current_checksum:
            raise ValueError(
                "Source dataset checksum mismatch on resume; file changed since checkpoint creation."
            )

    if ckpt is None:
        batch_id = batch_id or str(uuid.uuid4())
        inv_row = db.execute(
            select(DatasetInventory).where(DatasetInventory.file_name == csv_path.name)
        ).scalar_one_or_none()
        estimated = max_rows if is_sample else (inv_row.row_count if inv_row else 0)
        ckpt = IngestionCheckpoint(
            batch_id=batch_id,
            source_path=str(csv_path),
            source_checksum_sha256=current_checksum,
            dataset_category="options_eod",
            total_rows_estimated=estimated,
            last_processed_row=0,
            is_sample=is_sample,
            status="RUNNING",
            updated_at=datetime.now(timezone.utc),
        )
        db.add(ckpt)
        try:
            db.commit()
            db.refresh(ckpt)
        except IntegrityError as exc:
            db.rollback()
            raise ConcurrentIngestionError(
                f"Bulk options ingestion already RUNNING for {csv_path.name}."
            ) from exc
    else:
        # Atomic resume lock: only transition to RUNNING if not already RUNNING
        res = db.execute(
            update(IngestionCheckpoint)
            .where(
                IngestionCheckpoint.batch_id == batch_id,
                IngestionCheckpoint.status != "RUNNING",
            )
            .values(
                status="RUNNING",
                cancel_requested=False,
                updated_at=datetime.now(timezone.utc),
            )
        )
        if res.rowcount == 0:
            db.rollback()
            raise ConcurrentIngestionError(
                f"Batch {batch_id} is already RUNNING or cannot be resumed concurrently."
            )
        try:
            db.commit()
            db.refresh(ckpt)
        except IntegrityError as exc:
            db.rollback()
            raise ConcurrentIngestionError(
                f"Bulk options ingestion already RUNNING for {csv_path.name}."
            ) from exc

    candle_repo = CandleRepository(db)

    # Pre-load existing nse_bhavcopy instruments in one query for fast lookup
    inst_cache: dict[str, int] = {
        row[0]: row[1]
        for row in db.execute(
            select(Instrument.symbol, Instrument.id).where(
                Instrument.provider == "nse_bhavcopy"
            )
        ).all()
    }

    start_row = ckpt.last_processed_row
    processed_this_run = 0

    def _flush_chunk(
        pending_instruments: dict[str, dict[str, object]],
        grouped_candles: dict[str, list[NormalizedCandle]],
    ) -> None:
        now_utc = datetime.now(timezone.utc)
        if pending_instruments:
            inst_rows = list(pending_instruments.values())
            for i in range(0, len(inst_rows), 2000):
                batch_inst = inst_rows[i : i + 2000]
                stmt = (
                    pg_insert(Instrument)
                    .values(batch_inst)
                    .on_conflict_do_update(
                        constraint="uq_instruments_provider_pid",
                        set_={"updated_at": now_utc},
                    )
                    .returning(Instrument.symbol, Instrument.id)
                )
                for sym, iid in db.execute(stmt).all():
                    inst_cache[sym] = iid
            pending_instruments.clear()

        all_rows = []
        for sym, c_list in grouped_candles.items():
            cid = inst_cache[sym]
            for c in c_list:
                all_rows.append(
                    {
                        "instrument_id": cid,
                        "timestamp": c.timestamp,
                        "timeframe": c.timeframe,
                        "open": c.open,
                        "high": c.high,
                        "low": c.low,
                        "close": c.close,
                        "settlement_price": c.settlement_price,
                        "volume": c.volume,
                        "open_interest": c.open_interest,
                        "implied_volatility": c.implied_volatility,
                        "delta": c.delta,
                        "gamma": c.gamma,
                        "theta": c.theta,
                        "vega": c.vega,
                        "provider": c.provider,
                        "source_version": c.source_version,
                        "quality_status": c.quality_status,
                        "tradability_status": c.tradability_status,
                        "ingested_at": now_utc,
                    }
                )
        for i in range(0, len(all_rows), 2000):
            batch_rows = all_rows[i : i + 2000]
            c_stmt = (
                pg_insert(MarketCandle)
                .values(batch_rows)
                .on_conflict_do_update(
                    constraint="uq_market_candles_inst_tf_ts_prov",
                    set_={
                        "open": pg_insert(MarketCandle).excluded.open,
                        "high": pg_insert(MarketCandle).excluded.high,
                        "low": pg_insert(MarketCandle).excluded.low,
                        "close": pg_insert(MarketCandle).excluded.close,
                        "settlement_price": pg_insert(MarketCandle).excluded.settlement_price,
                        "volume": pg_insert(MarketCandle).excluded.volume,
                        "open_interest": pg_insert(MarketCandle).excluded.open_interest,
                        "source_version": pg_insert(MarketCandle).excluded.source_version,
                        "quality_status": pg_insert(MarketCandle).excluded.quality_status,
                        "tradability_status": pg_insert(MarketCandle).excluded.tradability_status,
                        "ingested_at": pg_insert(MarketCandle).excluded.ingested_at,
                    },
                )
                .returning(literal_column("(xmax = 0)").label("inserted"))
            )
            flags = db.execute(c_stmt).scalars().all()
            ins = sum(1 for f in flags if f)
            ckpt.inserted_rows += ins
            ckpt.updated_rows += len(flags) - ins
        grouped_candles.clear()

    try:
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            pending_instruments: dict[str, dict[str, object]] = {}
            grouped_candles: dict[str, list[NormalizedCandle]] = {}
            now_utc = datetime.now(timezone.utc)

            for idx, row in enumerate(reader, start=1):
                if idx <= start_row:
                    continue
                if max_rows is not None and idx > max_rows:
                    break

                try:
                    trade_d = date.fromisoformat(row["trade_date"])
                    expiry_d = date.fromisoformat(row["expiry_date"])
                    strike = Decimal(str(row["strike_price"]))
                    opt_type = row["option_type"].strip().upper()
                    underlying = row["symbol"].strip().upper()
                    contract_sym = f"{underlying}_{expiry_d.isoformat()}_{strike}_{opt_type}"

                    if opt_type not in ("CE", "PE") or strike <= 0 or expiry_d < trade_d:
                        ckpt.rejected_rows += 1
                        db.add(
                            QuarantinedRecord(
                                batch_id=ckpt.batch_id,
                                source_name=csv_path.name,
                                instrument_identifier=contract_sym,
                                timeframe="1d",
                                reason="invalid_contract_metadata",
                                raw_row=dict(row),
                            )
                        )
                        processed_this_run += 1
                        continue

                    ts = ensure_utc(
                        datetime(trade_d.year, trade_d.month, trade_d.day, 15, 30),
                        "Asia/Kolkata",
                    )
                    open_val = Decimal(str(row["open"]))
                    high_val = Decimal(str(row["high"]))
                    low_val = Decimal(str(row["low"]))
                    close_val = Decimal(str(row["close"]))
                    settle_raw = row.get("settle_price")
                    settle_val = (
                        Decimal(str(settle_raw))
                        if settle_raw not in ("", None)
                        else None
                    )
                    vol = int(float(row["volume_qty"] or 0))
                    oi_raw = row.get("open_interest")
                    oi = int(float(oi_raw)) if oi_raw not in ("", None) else None

                    if vol < 0 or (oi is not None and oi < 0):
                        ckpt.rejected_rows += 1
                        db.add(
                            QuarantinedRecord(
                                batch_id=ckpt.batch_id,
                                source_name=csv_path.name,
                                instrument_identifier=contract_sym,
                                timeframe="1d",
                                reason="negative_volume_or_oi",
                                raw_row=dict(row),
                            )
                        )
                        processed_this_run += 1
                        continue

                    candle = NormalizedCandle(
                        provider="nse_bhavcopy",
                        symbol=contract_sym,
                        timeframe="1d",
                        timestamp=ts,
                        open=open_val,
                        high=high_val,
                        low=low_val,
                        close=close_val,
                        settlement_price=settle_val,
                        volume=vol,
                        open_interest=oi,
                        source_version=csv_path.name,
                        quality_status="VALID",
                        tradability_status="TRADED" if vol > 0 else "NO_TRADES",
                    )

                    if is_valid_ohlc(candle) or is_valid_eod_settlement_row(candle):
                        if contract_sym not in inst_cache and contract_sym not in pending_instruments:
                            pending_instruments[contract_sym] = {
                                "provider": "nse_bhavcopy",
                                "provider_instrument_id": contract_sym,
                                "exchange": "NSE",
                                "underlying": underlying,
                                "symbol": contract_sym,
                                "instrument_type": "OPTION",
                                "option_type": opt_type,
                                "strike_price": strike,
                                "expiry_date": expiry_d,
                                "metadata_source": csv_path.name,
                                "created_at": now_utc,
                                "updated_at": now_utc,
                            }
                        grouped_candles.setdefault(contract_sym, []).append(candle)
                    else:
                        ckpt.rejected_rows += 1
                        db.add(
                            QuarantinedRecord(
                                batch_id=ckpt.batch_id,
                                source_name=csv_path.name,
                                instrument_identifier=contract_sym,
                                timeframe="1d",
                                reason="invalid_eod_ohlc",
                                raw_row=dict(row),
                            )
                        )
                except (ValueError, KeyError, TypeError, InvalidOperation):
                    ckpt.rejected_rows += 1
                    db.add(
                        QuarantinedRecord(
                            batch_id=ckpt.batch_id,
                            source_name=csv_path.name,
                            instrument_identifier=str(row.get("symbol", "UNKNOWN")),
                            timeframe="1d",
                            reason="malformed_csv_row",
                            raw_row=dict(row),
                        )
                    )

                processed_this_run += 1
                if processed_this_run % chunk_size == 0:
                    _flush_chunk(pending_instruments, grouped_candles)
                    ckpt.last_processed_row = idx
                    ckpt.updated_at = datetime.now(timezone.utc)
                    db.commit()
                    db.refresh(ckpt)
                    if ckpt.cancel_requested:
                        ckpt.status = "CANCELLED"
                        db.commit()
                        return ckpt

            _flush_chunk(pending_instruments, grouped_candles)
            ckpt.last_processed_row = start_row + processed_this_run

        ckpt.status = "SAMPLE_COMPLETED" if is_sample else "COMPLETED"
        ckpt.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(ckpt)
        return ckpt
    except Exception as exc:
        db.rollback()
        persisted = db.execute(
            select(IngestionCheckpoint).where(IngestionCheckpoint.batch_id == batch_id)
        ).scalar_one_or_none()
        if persisted:
            persisted.status = "FAILED"
            persisted.error_message = str(exc)
            persisted.updated_at = datetime.now(timezone.utc)
            db.commit()
        raise
