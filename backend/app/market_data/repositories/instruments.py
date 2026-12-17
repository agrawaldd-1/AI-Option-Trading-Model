from datetime import date, datetime, timezone

from sqlalchemy import Select, distinct, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.market_data.schemas.instrument import NormalizedInstrument
from app.models.instrument import Instrument


class InstrumentRepository:
    """Repository for standardized instrument and option-contract records."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def upsert_instrument(self, item: NormalizedInstrument) -> Instrument:
        now_utc = datetime.now(timezone.utc)
        stmt = (
            insert(Instrument)
            .values(
                provider=item.provider,
                provider_instrument_id=item.provider_instrument_id,
                exchange=item.exchange,
                underlying=item.underlying,
                symbol=item.symbol,
                instrument_type=item.instrument_type,
                option_type=item.option_type,
                strike_price=item.strike_price,
                expiry_date=item.expiry_date,
                lot_size=item.lot_size,
                tick_size=item.tick_size,
                metadata_source=item.metadata_source,
                created_at=now_utc,
                updated_at=now_utc,
            )
            .on_conflict_do_update(
                constraint="uq_instruments_provider_pid",
                set_={
                    "symbol": item.symbol,
                    "lot_size": item.lot_size,
                    "tick_size": item.tick_size,
                    "metadata_source": item.metadata_source,
                    "updated_at": now_utc,
                },
            )
            .returning(Instrument)
        )
        result = self._db.execute(stmt)
        self._db.flush()
        return result.scalar_one()

    def get_by_id(self, instrument_id: int) -> Instrument | None:
        return self._db.get(Instrument, instrument_id)

    def get_by_symbol(self, provider: str, symbol: str) -> Instrument | None:
        stmt = select(Instrument).where(
            Instrument.provider == provider,
            Instrument.symbol == symbol,
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def list_instruments(
        self,
        underlying: str | None = None,
        instrument_type: str | None = None,
        option_type: str | None = None,
        expiry_date: date | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Instrument]:
        stmt: Select[tuple[Instrument]] = select(Instrument)
        if underlying:
            stmt = stmt.where(Instrument.underlying == underlying)
        if instrument_type:
            stmt = stmt.where(Instrument.instrument_type == instrument_type)
        if option_type:
            stmt = stmt.where(Instrument.option_type == option_type)
        if expiry_date:
            stmt = stmt.where(Instrument.expiry_date == expiry_date)
        stmt = stmt.order_by(Instrument.id.asc()).limit(limit).offset(offset)
        return list(self._db.execute(stmt).scalars().all())

    def list_expiries(self, underlying: str = "NIFTY") -> list[date]:
        stmt = (
            select(distinct(Instrument.expiry_date))
            .where(
                Instrument.underlying == underlying,
                Instrument.expiry_date.is_not(None),
            )
            .order_by(Instrument.expiry_date.asc())
        )
        return [row for row in self._db.execute(stmt).scalars().all() if row is not None]
