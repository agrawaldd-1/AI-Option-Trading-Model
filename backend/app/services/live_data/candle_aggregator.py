from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.market_data.services.trading_calendar import is_nse_trading_day
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle

IST = ZoneInfo("Asia/Kolkata")


class LiveCandleAggregator:
    """Maintains separate forming and completed 5m candle states using NSE session alignment."""

    def __init__(self) -> None:
        self.forming: dict[str, dict[str, Any]] = {}
        self.completed: list[dict[str, Any]] = []

    def add_tick(
        self,
        symbol: str,
        exchange_ts: datetime,
        price: float,
        volume: int = 0,
        *,
        received_at: datetime | None = None,
        open_interest: int | None = None,
    ) -> dict[str, Any] | None:
        ex = exchange_ts if exchange_ts.tzinfo else exchange_ts.replace(tzinfo=timezone.utc)
        rec = received_at or datetime.now(timezone.utc)
        if rec.tzinfo is None:
            rec = rec.replace(tzinfo=timezone.utc)
        ist_dt = ex.astimezone(IST)
        if not is_nse_trading_day(ist_dt.date()):
            return None
        if not (time(9, 15) <= ist_dt.time() <= time(15, 30)):
            return None

        bucket_min = (ist_dt.minute // 5) * 5
        bucket_start_ist = ist_dt.replace(minute=bucket_min, second=0, microsecond=0)
        bucket_start_utc = bucket_start_ist.astimezone(timezone.utc)

        cur = self.forming.get(symbol)
        completed_bar: dict[str, Any] | None = None
        if cur is not None and cur["timestamp"] < bucket_start_utc:
            cur["completed"] = True
            bar_close = cur["timestamp"] + timedelta(minutes=5)
            cur["available_at"] = max(bar_close, cur.get("last_received_at", bar_close))
            self.completed.append(cur)
            completed_bar = cur
            cur = None

        if cur is None:
            self.forming[symbol] = {
                "symbol": symbol,
                "timeframe": "5m",
                "timestamp": bucket_start_utc,
                "open": float(price),
                "high": float(price),
                "low": float(price),
                "close": float(price),
                "volume": max(0, int(volume)),
                "open_interest": open_interest,
                "last_received_at": rec,
                "completed": False,
            }
        else:
            cur["high"] = max(cur["high"], float(price))
            cur["low"] = min(cur["low"], float(price))
            cur["close"] = float(price)
            cur["volume"] += max(0, int(volume))
            if open_interest is not None:
                cur["open_interest"] = open_interest
            cur["last_received_at"] = max(cur["last_received_at"], rec)
        return completed_bar


def _bucket_start_for_timeframe(ts_utc: datetime, target_timeframe: str) -> datetime:
    ist_dt = ts_utc.astimezone(IST)
    if target_timeframe == "15m":
        bmin = (ist_dt.minute // 15) * 15
        return ist_dt.replace(minute=bmin, second=0, microsecond=0).astimezone(timezone.utc)
    if target_timeframe == "1h":
        # NSE hourly buckets align from 09:15 IST (09:15, 10:15, ..., 15:15 partial)
        mins_since_open = (ist_dt.hour * 60 + ist_dt.minute) - (9 * 60 + 15)
        idx = max(0, mins_since_open // 60)
        start_total_min = (9 * 60 + 15) + idx * 60
        return ist_dt.replace(
            hour=start_total_min // 60,
            minute=start_total_min % 60,
            second=0,
            microsecond=0,
        ).astimezone(timezone.utc)
    if target_timeframe == "1d":
        return ist_dt.replace(hour=9, minute=15, second=0, microsecond=0).astimezone(timezone.utc)
    raise ValueError(f"Unsupported aggregation timeframe: {target_timeframe}")


def aggregate_higher_timeframes_from_5m(
    bars_5m: list[dict[str, Any]],
    target_timeframe: str,
) -> list[dict[str, Any]]:
    """Aggregate completed 5m bars into calendar-aware 15m, 1h, or 1d bars."""
    if not bars_5m:
        return []
    grouped: dict[tuple[str, datetime], list[dict[str, Any]]] = {}
    for bar in sorted(bars_5m, key=lambda b: b["timestamp"]):
        b_start = _bucket_start_for_timeframe(bar["timestamp"], target_timeframe)
        grouped.setdefault((bar["symbol"], b_start), []).append(bar)

    out: list[dict[str, Any]] = []
    for (sym, b_start), group in sorted(grouped.items(), key=lambda kv: kv[0][1]):
        out.append(
            {
                "symbol": sym,
                "timeframe": target_timeframe,
                "timestamp": b_start,
                "open": float(group[0]["open"]),
                "high": max(float(g["high"]) for g in group),
                "low": min(float(g["low"]) for g in group),
                "close": float(group[-1]["close"]),
                "volume": sum(int(g.get("volume", 0)) for g in group),
                "open_interest": group[-1].get("open_interest"),
                "completed": True,
            }
        )
    return out


def persist_completed_candle(
    db: Session,
    bar: dict[str, Any],
    *,
    data_source: str = "FYERS_LIVE_V3",
) -> bool:
    """Idempotently persist a completed candle into MarketCandle."""
    if not bar.get("completed"):
        return False
    inst = db.execute(select(Instrument).where(Instrument.symbol == bar["symbol"]).limit(1)).scalar_one_or_none()
    if inst is None:
        return False
    stmt = (
        pg_insert(MarketCandle)
        .values(
            instrument_id=inst.id,
            timeframe=bar["timeframe"],
            timestamp=bar["timestamp"],
            open=Decimal(str(bar["open"])),
            high=Decimal(str(bar["high"])),
            low=Decimal(str(bar["low"])),
            close=Decimal(str(bar["close"])),
            volume=int(bar.get("volume", 0)),
            open_interest=bar.get("open_interest"),
            provider="fyers",
            source_version=data_source,
            quality_status="VALID",
        )
        .on_conflict_do_nothing(constraint="uq_market_candles_inst_tf_ts_prov")
    )
    res = db.execute(stmt)
    db.commit()
    return int(res.rowcount or 0) > 0
