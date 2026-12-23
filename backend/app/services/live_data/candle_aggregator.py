from datetime import date, datetime, time, timedelta, timezone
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
    """
    Maintains separate forming and completed 5m candle states using NSE session alignment.
    Prevents 15:30 IST boundary from creating an extra invalid 5m candle, and marks
    intervals with disconnects/gaps as partial rather than VALID complete candles.
    """

    def __init__(self) -> None:
        self.forming: dict[str, dict[str, Any]] = {}
        self.completed: list[dict[str, Any]] = []
        self._disconnected_windows: dict[str, list[tuple[datetime, datetime]]] = {}

    def mark_interval_disconnected(self, symbol: str, gap_start: datetime, gap_end: datetime) -> None:
        self._disconnected_windows.setdefault(symbol, []).append((gap_start, gap_end))

    def _overlaps_disconnect(self, symbol: str, bar_start: datetime, bar_end: datetime) -> bool:
        for gs, ge in self._disconnected_windows.get(symbol, []):
            if gs < bar_end and ge > bar_start:
                return True
        return False

    def add_tick(
        self,
        symbol: str,
        exchange_ts: datetime,
        price: float,
        volume: int | None = 0,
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
        t_ist = ist_dt.time()
        # Reject before 09:15 or after 15:30; at exact 15:30:00 clamp into the 15:25 bucket so no 15:30 bar is created
        if t_ist < time(9, 15) or t_ist > time(15, 30):
            return None
        if t_ist == time(15, 30):
            bucket_start_ist = ist_dt.replace(hour=15, minute=25, second=0, microsecond=0)
        else:
            bucket_min = (ist_dt.minute // 5) * 5
            bucket_start_ist = ist_dt.replace(minute=bucket_min, second=0, microsecond=0)
        bucket_start_utc = bucket_start_ist.astimezone(timezone.utc)

        cur = self.forming.get(symbol)
        completed_bar: dict[str, Any] | None = None
        if cur is not None and cur["timestamp"] < bucket_start_utc:
            bar_close = cur["timestamp"] + timedelta(minutes=5)
            has_gap = self._overlaps_disconnect(symbol, cur["timestamp"], bar_close)
            cur["completed"] = not has_gap
            cur["quality_status"] = "PARTIAL_GAP" if has_gap else "VALID"
            cur["available_at"] = max(bar_close, cur.get("last_received_at", bar_close))
            if cur["completed"]:
                self.completed.append(cur)
            completed_bar = cur
            cur = None

        inc_vol = max(0, int(volume)) if volume is not None else 0
        if cur is None:
            self.forming[symbol] = {
                "symbol": symbol,
                "timeframe": "5m",
                "timestamp": bucket_start_utc,
                "open": float(price),
                "high": float(price),
                "low": float(price),
                "close": float(price),
                "volume": inc_vol,
                "open_interest": open_interest,
                "last_received_at": rec,
                "completed": False,
                "quality_status": "FORMING",
            }
        else:
            cur["high"] = max(cur["high"], float(price))
            cur["low"] = min(cur["low"], float(price))
            cur["close"] = float(price)
            cur["volume"] += inc_vol
            if open_interest is not None:
                cur["open_interest"] = open_interest
            cur["last_received_at"] = max(cur["last_received_at"], rec)
        return completed_bar

    def finalize_session_end(
        self,
        symbol: str,
        session_date_ist: date,
        *,
        finalized_at: datetime | None = None,
    ) -> dict[str, Any] | None:
        """Close and finalize the last forming 5m candle at NSE session end (15:30 IST)."""
        cur = self.forming.get(symbol)
        if cur is None or cur["timestamp"].astimezone(IST).date() != session_date_ist:
            return None
        self.forming.pop(symbol)
        bar_close = cur["timestamp"] + timedelta(minutes=5)
        has_gap = self._overlaps_disconnect(symbol, cur["timestamp"], bar_close)
        cur["completed"] = not has_gap
        cur["quality_status"] = "PARTIAL_GAP" if has_gap else "VALID"
        session_close_utc = datetime.combine(session_date_ist, time(15, 30), tzinfo=IST).astimezone(timezone.utc)
        ref = finalized_at or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        cur["available_at"] = max(bar_close, session_close_utc, cur.get("last_received_at", ref))
        if cur["completed"]:
            self.completed.append(cur)
        return cur


def _bucket_start_and_expected_bars(ts_utc: datetime, target_timeframe: str) -> tuple[datetime, int, datetime]:
    ist_dt = ts_utc.astimezone(IST)
    if target_timeframe == "15m":
        bmin = (ist_dt.minute // 15) * 15
        b_start = ist_dt.replace(minute=bmin, second=0, microsecond=0).astimezone(timezone.utc)
        return b_start, 3, b_start + timedelta(minutes=15)
    if target_timeframe == "1h":
        mins_since_open = (ist_dt.hour * 60 + ist_dt.minute) - (9 * 60 + 15)
        idx = max(0, mins_since_open // 60)
        start_total_min = (9 * 60 + 15) + idx * 60
        b_start_ist = ist_dt.replace(
            hour=start_total_min // 60,
            minute=start_total_min % 60,
            second=0,
            microsecond=0,
        )
        b_start = b_start_ist.astimezone(timezone.utc)
        if b_start_ist.time() == time(15, 15):
            return b_start, 3, b_start + timedelta(minutes=15)
        return b_start, 12, b_start + timedelta(hours=1)
    if target_timeframe == "1d":
        b_start = ist_dt.replace(hour=9, minute=15, second=0, microsecond=0).astimezone(timezone.utc)
        b_close = ist_dt.replace(hour=15, minute=30, second=0, microsecond=0).astimezone(timezone.utc)
        return b_start, 75, b_close
    raise ValueError(f"Unsupported aggregation timeframe: {target_timeframe}")


def _are_consecutive_5m_bars(group: list[dict[str, Any]], b_start: datetime, expected_count: int) -> bool:
    if len(group) != expected_count:
        return False
    expected_ts = [b_start + timedelta(minutes=5 * i) for i in range(expected_count)]
    actual_ts = [g["timestamp"] for g in group]
    return actual_ts == expected_ts


def aggregate_higher_timeframes_from_5m(
    bars_5m: list[dict[str, Any]],
    target_timeframe: str,
) -> list[dict[str, Any]]:
    """
    Aggregate completed VALID 5m bars into calendar-aligned 15m, 1h, or 1d bars ONLY when
    all consecutive constituent 5m candles for the full interval are present.
    """
    if not bars_5m:
        return []
    grouped: dict[tuple[str, datetime], tuple[int, datetime, list[dict[str, Any]]]] = {}
    for bar in sorted(bars_5m, key=lambda b: b["timestamp"]):
        if not bar.get("completed") or bar.get("quality_status", "VALID") != "VALID":
            continue
        b_start, exp_count, b_close = _bucket_start_and_expected_bars(bar["timestamp"], target_timeframe)
        key = (bar["symbol"], b_start)
        if key not in grouped:
            grouped[key] = (exp_count, b_close, [])
        grouped[key][2].append(bar)

    out: list[dict[str, Any]] = []
    for (sym, b_start), (exp_count, b_close, group) in sorted(grouped.items(), key=lambda kv: kv[0][1]):
        by_ts = {g["timestamp"]: g for g in group}
        ordered = [by_ts[ts] for ts in sorted(by_ts)]
        if not _are_consecutive_5m_bars(ordered, b_start, exp_count):
            continue
        max_avail = max(
            [b_close] + [g["available_at"] for g in ordered if g.get("available_at") is not None]
        )
        out.append(
            {
                "symbol": sym,
                "timeframe": target_timeframe,
                "timestamp": b_start,
                "available_at": max_avail,
                "open": float(ordered[0]["open"]),
                "high": max(float(g["high"]) for g in ordered),
                "low": min(float(g["low"]) for g in ordered),
                "close": float(ordered[-1]["close"]),
                "volume": sum(int(g.get("volume", 0)) for g in ordered),
                "open_interest": ordered[-1].get("open_interest"),
                "completed": True,
                "quality_status": "VALID",
            }
        )
    return out


def persist_completed_candle(
    db: Session,
    bar: dict[str, Any],
    *,
    data_source: str = "FYERS_LIVE_V3",
) -> bool:
    """Idempotently persist a completed VALID candle with actual availability provenance into MarketCandle."""
    if not bar.get("completed") or bar.get("quality_status", "VALID") != "VALID":
        return False
    inst = db.execute(select(Instrument).where(Instrument.symbol == bar["symbol"]).limit(1)).scalar_one_or_none()
    if inst is None:
        return False
    avail = bar.get("available_at")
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
            available_at=avail,
        )
        .on_conflict_do_nothing(constraint="uq_market_candles_inst_tf_ts_prov")
    )
    res = db.execute(stmt)
    db.commit()
    return int(res.rowcount or 0) > 0


def reconcile_live_candles_with_historical(
    live_bars: list[dict[str, Any]],
    *,
    provider: Any,
    symbol: str,
    session_date_ist: date,
) -> dict[str, Any]:
    """Reconcile completed live 5m OHLC candles against genuine FYERS historical candles."""
    hist_res = provider.get_historical_candles(
        symbol=symbol,
        timeframe="5m",
        start_date=session_date_ist,
        end_date=session_date_ist,
    )
    hist_by_ts = {c.timestamp: c for c in hist_res.items}
    matched = 0
    max_close_diff = 0.0
    mismatches: list[dict[str, Any]] = []
    for lb in live_bars:
        if lb.get("symbol") != symbol or not lb.get("completed"):
            continue
        hb = hist_by_ts.get(lb["timestamp"])
        if hb is None:
            continue
        matched += 1
        c_diff = abs(float(lb["close"]) - float(hb.close))
        max_close_diff = max(max_close_diff, c_diff)
        if c_diff > 1e-2:
            mismatches.append(
                {
                    "timestamp": lb["timestamp"].isoformat(),
                    "live_close": float(lb["close"]),
                    "hist_close": float(hb.close),
                    "diff": round(c_diff, 4),
                }
            )
    return {
        "symbol": symbol,
        "session_date": session_date_ist.isoformat(),
        "live_completed_count": len([b for b in live_bars if b.get("symbol") == symbol and b.get("completed")]),
        "historical_count": len(hist_res.items),
        "matched_count": matched,
        "max_close_diff": round(max_close_diff, 4),
        "mismatches": mismatches,
    }
