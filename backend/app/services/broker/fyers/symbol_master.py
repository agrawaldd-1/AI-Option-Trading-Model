from datetime import datetime, timezone
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.market_data.schemas.instrument import NormalizedInstrument
from app.models.instrument import Instrument


def upsert_instruments_from_provider(
    db: Session,
    instruments: Iterable[NormalizedInstrument],
) -> dict[str, int]:
    """
    Synchronize verified instrument metadata into PostgreSQL Instrument table.
    Never fabricates lot_size or expiry metadata.
    """
    created = 0
    updated = 0
    for item in instruments:
        existing = db.execute(
            select(Instrument).where(Instrument.symbol == item.symbol).limit(1)
        ).scalar_one_or_none()
        if existing is None:
            db.add(
                Instrument(
                    provider=item.provider,
                    provider_instrument_id=item.provider_instrument_id,
                    symbol=item.symbol,
                    exchange=item.exchange,
                    instrument_type=item.instrument_type,
                    underlying=item.underlying,
                    option_type=item.option_type,
                    strike_price=item.strike_price,
                    expiry_date=item.expiry_date,
                    lot_size=item.lot_size,
                    tick_size=item.tick_size,
                    metadata_source=item.metadata_source,
                )
            )
            created += 1
        else:
            if item.lot_size is not None and existing.lot_size is None:
                existing.lot_size = item.lot_size
            if item.tick_size is not None and existing.tick_size is None:
                existing.tick_size = item.tick_size
            updated += 1
    db.commit()
    return {"created": created, "updated": updated}


__all__ = ["NormalizedInstrument", "upsert_instruments_from_provider"]
