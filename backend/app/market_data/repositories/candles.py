from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.market_data.schemas.candle import NormalizedCandle
from app.models.market_candle import MarketCandle


class CandleRepository:
    """Idempotent repository for normalized market candles."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def upsert_candles(
        self,
        instrument_id: int,
        candles: list[NormalizedCandle],
    ) -> tuple[int, int]:
        """Insert or update candles idempotently; returns (inserted_count, updated_count)."""
        if not candles:
            return 0, 0

        timestamps = [c.timestamp for c in candles]
        timeframe = candles[0].timeframe
        provider = candles[0].provider

        existing_ts = set(
            self._db.execute(
                select(MarketCandle.timestamp).where(
                    MarketCandle.instrument_id == instrument_id,
                    MarketCandle.timeframe == timeframe,
                    MarketCandle.provider == provider,
                    MarketCandle.timestamp.in_(timestamps),
                )
            )
            .scalars()
            .all()
        )

        now_utc = datetime.now(timezone.utc)
        rows = [
            {
                "instrument_id": instrument_id,
                "timestamp": c.timestamp,
                "timeframe": c.timeframe,
                "open": c.open,
                "high": c.high,
                "low": c.low,
                "close": c.close,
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
            for c in candles
        ]

        stmt = insert(MarketCandle).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_market_candles_inst_tf_ts_prov",
            set_={
                "open": stmt.excluded.open,
                "high": stmt.excluded.high,
                "low": stmt.excluded.low,
                "close": stmt.excluded.close,
                "volume": stmt.excluded.volume,
                "open_interest": stmt.excluded.open_interest,
                "implied_volatility": stmt.excluded.implied_volatility,
                "delta": stmt.excluded.delta,
                "gamma": stmt.excluded.gamma,
                "theta": stmt.excluded.theta,
                "vega": stmt.excluded.vega,
                "source_version": stmt.excluded.source_version,
                "quality_status": stmt.excluded.quality_status,
                "tradability_status": stmt.excluded.tradability_status,
                "ingested_at": stmt.excluded.ingested_at,
            },
        )
        self._db.execute(stmt)
        self._db.flush()

        updated = sum(1 for c in candles if c.timestamp in existing_ts)
        inserted = len(candles) - updated
        return inserted, updated

    def query_candles(
        self,
        instrument_id: int,
        timeframe: str,
        start_ts: datetime | None = None,
        end_ts: datetime | None = None,
        limit: int = 500,
        offset: int = 0,
    ) -> list[MarketCandle]:
        stmt = select(MarketCandle).where(
            MarketCandle.instrument_id == instrument_id,
            MarketCandle.timeframe == timeframe,
        )
        if start_ts:
            stmt = stmt.where(MarketCandle.timestamp >= start_ts)
        if end_ts:
            stmt = stmt.where(MarketCandle.timestamp <= end_ts)
        stmt = stmt.order_by(MarketCandle.timestamp.asc()).limit(limit).offset(offset)
        return list(self._db.execute(stmt).scalars().all())
