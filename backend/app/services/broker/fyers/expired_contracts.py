import hashlib
import json
import uuid
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.market_data.schemas.candle import SupportedTimeframe
from app.models.instrument import Instrument
from app.models.live_data import ExpiredOptionsDownloadCheckpoint
from app.models.market_candle import MarketCandle
from app.services.broker.fyers.rate_limiter import check_expired_fo_daily_quota
from app.services.broker.fyers.symbol_master import upsert_instruments_from_provider


def record_expired_option_checkpoint(
    db: Session,
    *,
    expiry_date: date,
    symbol: str,
    payload_bytes: bytes,
    requests_used: int = 1,
) -> dict[str, Any]:
    quota = check_expired_fo_daily_quota(db)
    if not quota["quota_available"]:
        return {"status": "QUOTA_EXHAUSTED", **quota}
    c_hash = hashlib.sha256(payload_bytes).hexdigest()
    cp = ExpiredOptionsDownloadCheckpoint(
        checkpoint_uid=f"expcp_{uuid.uuid4().hex[:12]}",
        expiry_date=expiry_date,
        symbol=symbol,
        daily_requests_used=requests_used,
        content_hash=c_hash,
        status="COMPLETED",
        updated_at=datetime.now(timezone.utc),
    )
    db.add(cp)
    db.commit()
    return {"status": "RECORDED", "checkpoint_uid": cp.checkpoint_uid, "content_hash": c_hash, **quota}


def ingest_expired_options_with_quota(
    db: Session,
    *,
    provider: Any,
    underlying: str,
    expiry_date: date,
    timeframe: SupportedTimeframe = "5m",
    max_contracts: int = 5,
) -> dict[str, Any]:
    """
    Resumable expired-options ingestion using atomic quota accounting.
    Persists verified contract metadata into Instrument and OHLC candles into MarketCandle.
    Never treats historical OHLC candles as genuine executable bid/ask OptionQuote rows.
    """
    quota = check_expired_fo_daily_quota(db)
    if not quota["quota_available"]:
        return {"status": "QUOTA_EXHAUSTED", "candles_persisted": 0, **quota}

    contracts_res = provider.get_expired_contracts(underlying=underlying, expiry_date=expiry_date)
    upsert_instruments_from_provider(db, contracts_res.items)

    candles_persisted = 0
    requests_made = 1
    processed_symbols: list[str] = []

    for contract in contracts_res.items[:max_contracts]:
        already_done = db.execute(
            select(ExpiredOptionsDownloadCheckpoint)
            .where(
                ExpiredOptionsDownloadCheckpoint.expiry_date == expiry_date,
                ExpiredOptionsDownloadCheckpoint.symbol == contract.symbol,
                ExpiredOptionsDownloadCheckpoint.status == "COMPLETED",
            )
            .limit(1)
        ).scalar_one_or_none()
        if already_done is not None:
            continue

        cur_quota = check_expired_fo_daily_quota(db)
        if not cur_quota["quota_available"]:
            break

        inst = db.execute(select(Instrument).where(Instrument.symbol == contract.symbol).limit(1)).scalar_one()
        candle_res = provider.get_expired_historical_candles(
            instrument=contract,
            timeframe=timeframe,
            start_date=expiry_date,
            end_date=expiry_date,
            include_oi=True,
            include_greeks=False,
        )
        requests_made += 1
        for c in candle_res.items:
            stmt = (
                pg_insert(MarketCandle)
                .values(
                    instrument_id=inst.id,
                    timeframe=timeframe,
                    timestamp=c.timestamp,
                    open=c.open,
                    high=c.high,
                    low=c.low,
                    close=c.close,
                    volume=c.volume,
                    open_interest=c.open_interest,
                    provider="fyers",
                    source_version="FYERS_EXPIRED_FO_V3",
                    quality_status="VALID",
                )
                .on_conflict_do_nothing(constraint="uq_market_candles_inst_tf_ts_prov")
            )
            res = db.execute(stmt)
            candles_persisted += int(res.rowcount or 0)
        db.commit()

        payload_bytes = json.dumps(candle_res.raw_payload, sort_keys=True).encode("utf-8")
        record_expired_option_checkpoint(
            db,
            expiry_date=expiry_date,
            symbol=contract.symbol,
            payload_bytes=payload_bytes,
            requests_used=1,
        )
        processed_symbols.append(contract.symbol)

    return {
        "status": "COMPLETED",
        "expiry_date": expiry_date.isoformat(),
        "contracts_processed": len(processed_symbols),
        "candles_persisted": candles_persisted,
        "requests_made": requests_made,
        **check_expired_fo_daily_quota(db),
    }
