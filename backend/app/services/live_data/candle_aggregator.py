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
    - Prevents 15:30 IST boundary from creating an extra invalid 5m candle.
    - Marks mid-interval subscription starts and disconnected/gap intervals as partial
      (`PARTIAL_MID_INTERVAL` / `PARTIAL_GAP`) rather than `VALID` complete candles.
    - Preserves missing volume as unavailable (`volume_available=False`) rather than fabricated zero.
    """

    def __init__(self, *, enforce_mid_interval_guard: bool = True) -> None:
        self.forming: dict[str, dict[str, Any]] = {}
        self.completed: list[dict[str, Any]] = []
        self._seen_symbols: set[str] = set()
        self._enforce_mid_interval_guard = enforce_mid_interval_guard
        self._disconnected_windows: dict[str, list[tuple[datetime, datetime]]] = {}

    def mark_interval_disconnected(self, symbol: str, gap_start: datetime, gap_end: datetime) -> None:
        self._disconnected_windows.setdefault(symbol, []).append((gap_start, gap_end))

    def _overlaps_disconnect(self, symbol: str, bar_start: datetime, bar_end: datetime) -> bool:
        for gs, ge in self._disconnected_windows.get(symbol, []):
            if gs <= bar_end and ge >= bar_start:
                return True
        return False

    def add_tick(
        self,
        symbol: str,
        exchange_ts: datetime,
        price: float,
        volume: int | None = None,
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
        if t_ist < time(9, 15) or t_ist > time(15, 30):
            return None
        if t_ist == time(15, 30):
            bucket_start_ist = ist_dt.replace(hour=15, minute=25, second=0, microsecond=0)
        else:
            bucket_min = (ist_dt.minute // 5) * 5
            bucket_start_ist = ist_dt.replace(minute=bucket_min, second=0, microsecond=0)
        bucket_start_utc = bucket_start_ist.astimezone(timezone.utc)

        is_first_for_symbol = symbol not in self._seen_symbols
        self._seen_symbols.add(symbol)
        started_mid_interval = False
        if self._enforce_mid_interval_guard and is_first_for_symbol:
            # Mid-interval if first tick arrives > 60s into a 5m bucket (except 09:15 session open)
            if (ex - bucket_start_utc).total_seconds() > 60.0:
                started_mid_interval = True

        cur = self.forming.get(symbol)
        completed_bar: dict[str, Any] | None = None
        if cur is not None and cur["timestamp"] < bucket_start_utc:
            bar_close = cur["timestamp"] + timedelta(minutes=5)
            has_gap = self._overlaps_disconnect(symbol, cur["timestamp"], bar_close)
            is_mid = bool(cur.get("mid_interval_start"))
            if has_gap:
                cur["completed"] = False
                cur["quality_status"] = "PARTIAL_GAP"
            elif is_mid:
                cur["completed"] = False
                cur["quality_status"] = "PARTIAL_MID_INTERVAL"
            else:
                cur["completed"] = True
                cur["quality_status"] = "VALID"
            cur["finalized_at"] = rec
            cur["available_at"] = max(bar_close, cur["finalized_at"], cur.get("last_received_at", bar_close))
            if cur["completed"]:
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
                "volume": max(0, int(volume)) if volume is not None else 0,
                "volume_available": volume is not None,
                "open_interest": open_interest,
                "last_received_at": rec,
                "mid_interval_start": started_mid_interval,
                "completed": False,
                "quality_status": "FORMING",
            }
        else:
            cur["high"] = max(cur["high"], float(price))
            cur["low"] = min(cur["low"], float(price))
            cur["close"] = float(price)
            if volume is not None:
                cur["volume"] += max(0, int(volume))
                cur["volume_available"] = True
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
        is_mid = bool(cur.get("mid_interval_start"))
        if has_gap:
            cur["completed"] = False
            cur["quality_status"] = "PARTIAL_GAP"
        elif is_mid:
            cur["completed"] = False
            cur["quality_status"] = "PARTIAL_MID_INTERVAL"
        else:
            cur["completed"] = True
            cur["quality_status"] = "VALID"
        session_close_utc = datetime.combine(session_date_ist, time(15, 30), tzinfo=IST).astimezone(timezone.utc)
        ref = finalized_at or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        cur["finalized_at"] = ref
        cur["available_at"] = max(bar_close, session_close_utc, cur["finalized_at"], cur.get("last_received_at", ref))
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
        vol_avail = any(g.get("volume_available", False) for g in ordered)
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
                "volume": sum(int(g.get("volume", 0)) for g in ordered) if vol_avail else 0,
                "volume_available": vol_avail,
                "open_interest": ordered[-1].get("open_interest"),
                "completed": True,
                "quality_status": "VALID",
            }
        )
    return out


def _resolve_instrument(db: Session, symbol: str) -> Instrument | None:
    """Resolve live FYERS symbols to existing database Instrument rows."""
    alias_map: dict[str, tuple[str, ...]] = {
        "NSE:INDIAVIX-INDEX": ("NSE:INDIAVIX-INDEX", "NSE:INDIAVIX"),
        "NSE:NIFTY50-INDEX": ("NSE:NIFTY50-INDEX", "NIFTY"),
    }
    candidates = alias_map.get(symbol, (symbol,))
    return db.execute(select(Instrument).where(Instrument.symbol.in_(candidates)).limit(1)).scalar_one_or_none()


def persist_completed_candle(
    db: Session,
    bar: dict[str, Any],
    *,
    data_source: str = "FYERS_LIVE_V3",
) -> bool:
    """Idempotently persist a completed VALID candle with actual availability provenance into MarketCandle."""
    if not bar.get("completed") or bar.get("quality_status", "VALID") != "VALID":
        return False
    inst = _resolve_instrument(db, bar["symbol"])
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
        .returning(MarketCandle.id)
    )
    inserted_id = db.execute(stmt).scalar_one_or_none()
    db.commit()
    return inserted_id is not None


def reconcile_live_candles_with_historical(
    live_bars: list[dict[str, Any]],
    *,
    provider: Any,
    symbol: str,
    session_date_ist: date,
) -> dict[str, Any]:
    """Reconcile completed live 5m O/H/L/C/V independently against genuine FYERS historical candles."""
    hist_res = provider.get_historical_candles(
        symbol=symbol,
        timeframe="5m",
        start_date=session_date_ist,
        end_date=session_date_ist,
    )
    hist_by_ts = {c.timestamp: c for c in hist_res.items}
    matched = 0
    max_diffs = {"open": 0.0, "high": 0.0, "low": 0.0, "close": 0.0}
    volume_diffs: list[dict[str, Any]] = []
    mismatches: list[dict[str, Any]] = []

    for lb in live_bars:
        if lb.get("symbol") != symbol or not lb.get("completed"):
            continue
        hb = hist_by_ts.get(lb["timestamp"])
        if hb is None:
            continue
        matched += 1
        o_diff = abs(float(lb["open"]) - float(hb.open))
        h_diff = abs(float(lb["high"]) - float(hb.high))
        l_diff = abs(float(lb["low"]) - float(hb.low))
        c_diff = abs(float(lb["close"]) - float(hb.close))
        max_diffs["open"] = max(max_diffs["open"], o_diff)
        max_diffs["high"] = max(max_diffs["high"], h_diff)
        max_diffs["low"] = max(max_diffs["low"], l_diff)
        max_diffs["close"] = max(max_diffs["close"], c_diff)
        if lb.get("volume_available") and hb.volume is not None:
            v_diff = int(lb.get("volume", 0)) - int(hb.volume)
            if v_diff != 0:
                volume_diffs.append({"timestamp": lb["timestamp"].isoformat(), "live_vol": lb.get("volume"), "hist_vol": hb.volume, "diff": v_diff})
        if max(o_diff, h_diff, l_diff, c_diff) > 1e-2:
            mismatches.append(
                {
                    "timestamp": lb["timestamp"].isoformat(),
                    "open_diff": round(o_diff, 4),
                    "high_diff": round(h_diff, 4),
                    "low_diff": round(l_diff, 4),
                    "close_diff": round(c_diff, 4),
                }
            )
    return {
        "symbol": symbol,
        "session_date": session_date_ist.isoformat(),
        "live_completed_count": len([b for b in live_bars if b.get("symbol") == symbol and b.get("completed")]),
        "historical_count": len(hist_res.items),
        "matched_count": matched,
        "max_open_diff": round(max_diffs["open"], 4),
        "max_high_diff": round(max_diffs["high"], 4),
        "max_low_diff": round(max_diffs["low"], 4),
        "max_close_diff": round(max_diffs["close"], 4),
        "volume_diffs_count": len(volume_diffs),
        "mismatches": mismatches,
    }
