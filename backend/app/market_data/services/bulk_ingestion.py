import csv
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.market_data.repositories.candles import CandleRepository
from app.market_data.repositories.instruments import InstrumentRepository
from app.market_data.schemas.candle import NormalizedCandle
from app.market_data.schemas.instrument import NormalizedInstrument
from app.market_data.services.normalization import ensure_utc
from app.market_data.services.validation import is_valid_eod_settlement_row, is_valid_ohlc
from app.models.instrument import Instrument
from app.models.phase3_data import (
    DatasetInventory,
    IngestionCheckpoint,
    QuarantinedRecord,
)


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
    """Chunked, resumable, cancellable importer for NSE daily EOD options CSV."""
    if not csv_path.exists():
        raise FileNotFoundError(f"Options CSV not found: {csv_path}")

    is_sample = max_rows is not None and max_rows > 0
    ckpt: IngestionCheckpoint | None = None
    if batch_id:
        ckpt = db.execute(
            select(IngestionCheckpoint).where(IngestionCheckpoint.batch_id == batch_id)
        ).scalar_one_or_none()

    if ckpt is None:
        batch_id = batch_id or str(uuid.uuid4())
        inv_row = db.execute(
            select(DatasetInventory).where(DatasetInventory.file_name == csv_path.name)
        ).scalar_one_or_none()
        estimated = max_rows if is_sample else (inv_row.row_count if inv_row else 0)
        ckpt = IngestionCheckpoint(
            batch_id=batch_id,
            source_path=str(csv_path),
            dataset_category="options_eod",
            total_rows_estimated=estimated,
            last_processed_row=0,
            is_sample=is_sample,
            status="RUNNING",
            updated_at=datetime.now(timezone.utc),
        )
        db.add(ckpt)
        db.commit()
        db.refresh(ckpt)
    else:
        ckpt.status = "RUNNING"
        ckpt.cancel_requested = False
        ckpt.updated_at = datetime.now(timezone.utc)
        db.commit()

    inst_repo = InstrumentRepository(db)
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

    try:
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            grouped: dict[int, list[NormalizedCandle]] = {}

            for idx, row in enumerate(reader, start=1):
                if idx <= start_row:
                    continue
                if max_rows is not None and idx > max_rows:
                    break

                trade_d = date.fromisoformat(row["trade_date"])
                expiry_d = date.fromisoformat(row["expiry_date"])
                strike = Decimal(str(row["strike_price"]))
                opt_type = row["option_type"].strip().upper()
                underlying = row["symbol"].strip().upper()
                contract_sym = f"{underlying}_{expiry_d.isoformat()}_{strike}_{opt_type}"

                # Contract metadata validation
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
                close_raw = Decimal(str(row["close"]))
                settle_raw = Decimal(str(row["settle_price"] or 0))
                close_val = close_raw if close_raw > 0 else settle_raw
                vol = int(float(row["volume_qty"] or 0))
                oi = int(float(row["open_interest"] or 0))

                if vol < 0 or oi < 0:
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
                    open=Decimal(str(row["open"])),
                    high=Decimal(str(row["high"])),
                    low=Decimal(str(row["low"])),
                    close=close_val,
                    volume=vol,
                    open_interest=oi,
                    source_version=csv_path.name,
                    quality_status="VALID",
                    tradability_status="TRADED" if vol > 0 else "NO_TRADES",
                )

                if is_valid_ohlc(candle) or is_valid_eod_settlement_row(candle):
                    grouped.setdefault(inst_id, []).append(candle)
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

                processed_this_run += 1
                if processed_this_run % chunk_size == 0:
                    for cid, c_list in grouped.items():
                        ins, upd = candle_repo.upsert_candles(cid, c_list)
                        ckpt.inserted_rows += ins
                        ckpt.updated_rows += upd
                    grouped.clear()
                    ckpt.last_processed_row = idx
                    ckpt.updated_at = datetime.now(timezone.utc)
                    db.commit()
                    db.refresh(ckpt)
                    if ckpt.cancel_requested:
                        ckpt.status = "CANCELLED"
                        db.commit()
                        return ckpt

            for cid, c_list in grouped.items():
                ins, upd = candle_repo.upsert_candles(cid, c_list)
                ckpt.inserted_rows += ins
                ckpt.updated_rows += upd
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
