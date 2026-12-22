import asyncio
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal
from app.models.instrument import Instrument
from app.models.live_data import LiveFeedHealth, LiveIngestionJob, WebSocketSessionRecord
from app.models.market_candle import MarketCandle
from app.services.broker.fyers.authentication import get_auth_status
from app.services.broker.fyers.client import get_fyers_client
from app.services.broker.fyers.websocket_client import ReadOnlyFyersWSClient
from app.services.live_data.candle_aggregator import (
    LiveCandleAggregator,
    aggregate_higher_timeframes_from_5m,
    persist_completed_candle,
)
from app.services.live_data.option_recorder import record_live_option_quote
from app.services.live_data.tick_processor import LiveTickProcessor


class LiveIngestionWorkerManager:
    """Managed background WebSocket ingestion worker with concurrent-job protection."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._active_job_uid: str | None = None

    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def start_background(self, job_uid: str, symbols: list[str]) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop_event.clear()
            self._active_job_uid = job_uid
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(job_uid, symbols),
                daemon=True,
                name=f"live-ingestion-{job_uid}",
            )
            self._thread.start()
            return True

    def stop_background(self, timeout_sec: float = 2.0) -> None:
        with self._lock:
            self._stop_event.set()
            t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout_sec)
        with self._lock:
            self._thread = None
            self._active_job_uid = None

    def _run_loop(self, job_uid: str, symbols: list[str]) -> None:
        db = SessionLocal()
        ws_client = ReadOnlyFyersWSClient(db=db)
        tick_proc = LiveTickProcessor()
        agg = LiveCandleAggregator()
        try:
            asyncio.run(self._async_stream(db, job_uid, symbols, ws_client, tick_proc, agg))
        except Exception as exc:
            job = db.execute(select(LiveIngestionJob).where(LiveIngestionJob.job_uid == job_uid)).scalar_one_or_none()
            now = datetime.now(timezone.utc)
            if job is not None and job.status == "RUNNING":
                job.status = "FAILED"
                job.error_details = f"WORKER_ERROR:{exc.__class__.__name__}"
                job.completed_at = now
            db.add(
                LiveFeedHealth(
                    provider="fyers",
                    feed_status="ERROR",
                    ws_connected=False,
                    error_message=str(exc),
                    recorded_at=now,
                )
            )
            db.commit()
        finally:
            db.close()

    async def _async_stream(
        self,
        db: Session,
        job_uid: str,
        symbols: list[str],
        ws_client: ReadOnlyFyersWSClient,
        tick_proc: LiveTickProcessor,
        agg: LiveCandleAggregator,
    ) -> None:
        await ws_client.connect_and_subscribe(symbols)
        ws_sess = WebSocketSessionRecord(
            session_uid=f"ws_{uuid.uuid4().hex[:12]}",
            status="CONNECTED",
            subscribed_symbols_json=symbols,
            started_at=datetime.now(timezone.utc),
        )
        db.add(ws_sess)
        db.add(
            LiveFeedHealth(
                provider="fyers",
                feed_status="STREAMING",
                ws_connected=True,
                recorded_at=datetime.now(timezone.utc),
            )
        )
        db.commit()

        max_heartbeat_staleness_sec = 45.0
        while not self._stop_event.is_set():
            # Enforce token expiry/revocation in streaming loop
            from app.services.broker.fyers.token_manager import get_active_token_session
            from app.services.live_data.gap_recovery import record_detected_gap, recover_gaps_from_provider

            if get_active_token_session(db) is None and not self._settings_env_token():
                job = db.execute(select(LiveIngestionJob).where(LiveIngestionJob.job_uid == job_uid)).scalar_one_or_none()
                if job is not None and job.status == "RUNNING":
                    job.status = "STOPPED"
                    job.error_details = "TOKEN_EXPIRED_OR_REVOKED"
                    job.completed_at = datetime.now(timezone.utc)
                    db.commit()
                break

            try:
                batch = await ws_client._ws.receive_sample_ticks(count=1, timeout_seconds=1.0)
                for msg in batch:
                    if msg.get("s") == "ok" or msg.get("type") == "sub_ack":
                        ws_client.record_subscription_ack(msg)
                    else:
                        ws_client.record_heartbeat()
                        ws_client.enqueue_tick(msg)
                process_queued_ticks(db, job_uid=job_uid, ws_client=ws_client, tick_proc=tick_proc, agg=agg, ws_sess=ws_sess)
            except asyncio.TimeoutError:
                now = datetime.now(timezone.utc)
                job = db.execute(select(LiveIngestionJob).where(LiveIngestionJob.job_uid == job_uid)).scalar_one_or_none()
                if job is not None:
                    job.last_heartbeat_at = now
                    db.commit()
                if (
                    ws_client.last_heartbeat_at is not None
                    and (now - ws_client.last_heartbeat_at).total_seconds() > max_heartbeat_staleness_sec
                ):
                    await ws_client.reconnect_and_resubscribe()
                continue
            except Exception as ws_exc:
                gap_start = ws_client.last_heartbeat_at or datetime.now(timezone.utc)
                gap_end = datetime.now(timezone.utc)
                for sym in symbols:
                    record_detected_gap(db, instrument_symbol=sym, timeframe="5m", gap_start=gap_start, gap_end=gap_end)
                delay = ws_client.next_reconnect_delay()
                await asyncio.sleep(min(delay, 5.0))
                await ws_client.reconnect_and_resubscribe()
                try:
                    recover_gaps_from_provider(db, provider=get_fyers_client(db=db))
                except Exception:
                    pass
                ws_sess.status = "RECONNECTED"
                db.commit()
        await ws_client.close()
        ws_sess.status = "CLOSED"
        ws_sess.ended_at = datetime.now(timezone.utc)
        db.commit()

    @staticmethod
    def _settings_env_token() -> bool:
        return bool(get_settings().FYERS_ACCESS_TOKEN.strip())


_WORKER_MANAGER = LiveIngestionWorkerManager()


def process_queued_ticks(
    db: Session,
    *,
    job_uid: str,
    ws_client: ReadOnlyFyersWSClient,
    tick_proc: LiveTickProcessor,
    agg: LiveCandleAggregator,
    ws_sess: WebSocketSessionRecord | None = None,
) -> dict[str, int]:
    """Process all queued ticks deterministically into completed candles and option quotes."""
    job = db.execute(select(LiveIngestionJob).where(LiveIngestionJob.job_uid == job_uid)).scalar_one()
    events = 0
    candles = 0
    quotes = 0
    last_event_ts: datetime | None = None

    while True:
        raw = ws_client.pop_tick()
        if raw is None:
            break
        events += 1
        sym = str(raw.get("symbol") or "")
        ex_ts = raw.get("exchange_timestamp")
        if isinstance(ex_ts, str):
            ex_ts = datetime.fromisoformat(ex_ts)
        rec_at = raw.get("received_at")
        if isinstance(rec_at, str):
            rec_at = datetime.fromisoformat(rec_at)
        ltp = float(raw["ltp"]) if raw.get("ltp") is not None else -1.0

        res = tick_proc.process_tick(
            sym,
            ex_ts,
            ltp,
            received_at=rec_at,
            cumulative_volume=raw.get("volume"),
            bid_price=raw.get("bid_price"),
            ask_price=raw.get("ask_price"),
            bid_quantity=raw.get("bid_quantity"),
            ask_quantity=raw.get("ask_quantity"),
            open_interest=raw.get("oi"),
        )
        if not res["accepted"]:
            continue
        last_event_ts = res["received_at"]

        completed_5m = agg.add_tick(
            sym,
            res["exchange_timestamp"],
            res["ltp"],
            volume=res["delta_volume"],
            received_at=res["received_at"],
            open_interest=res.get("open_interest"),
        )
        if completed_5m is not None:
            if persist_completed_candle(db, completed_5m):
                candles += 1
            for tf in ("15m", "1h", "1d"):
                htf_bars = aggregate_higher_timeframes_from_5m(
                    [b for b in agg.completed if b["symbol"] == sym], tf
                )
                for hb in htf_bars:
                    if persist_completed_candle(db, hb):
                        candles += 1

        if raw.get("bid_price") is not None and raw.get("ask_price") is not None:
            inst = db.execute(select(Instrument).where(Instrument.symbol == sym).limit(1)).scalar_one_or_none()
            if inst is not None and inst.instrument_type == "OPTION":
                q_res = record_live_option_quote(
                    db,
                    instrument_id=inst.id,
                    exchange_timestamp=res["exchange_timestamp"],
                    available_at=res["available_at"],
                    ltp=res["ltp"],
                    bid_price=float(raw["bid_price"]),
                    ask_price=float(raw["ask_price"]),
                    bid_quantity=raw.get("bid_quantity"),
                    ask_quantity=raw.get("ask_quantity"),
                    volume=raw.get("volume"),
                    open_interest=raw.get("oi"),
                    received_at=res["received_at"],
                )
                if q_res.get("recorded") and q_res.get("inserted"):
                    quotes += 1

    now = datetime.now(timezone.utc)
    job.events_received += events
    job.candles_persisted += candles
    job.quotes_persisted += quotes
    job.queue_overflow_count = ws_client.overflow_count
    job.last_heartbeat_at = now
    if ws_sess is not None:
        ws_sess.messages_received += events
        ws_sess.duplicates_dropped = tick_proc.duplicates_dropped
        ws_sess.out_of_order_dropped = tick_proc.out_of_order_dropped
    if last_event_ts is not None:
        delay = max(0.0, (now - last_event_ts).total_seconds())
        db.add(
            LiveFeedHealth(
                provider="fyers",
                feed_status="STREAMING",
                ws_connected=ws_client.connected,
                last_event_at=last_event_ts,
                delay_seconds=delay,
                reconnect_count=ws_client.reconnect_count,
                recorded_at=now,
            )
        )
    db.commit()
    return {"events": events, "candles": candles, "quotes": quotes, "overflows": ws_client.overflow_count}


def start_live_ingestion_job(
    db: Session,
    *,
    symbols: list[str] | None = None,
    settings: Settings | None = None,
    spawn_worker: bool = True,
) -> dict[str, Any]:
    s = settings or get_settings()
    if not s.FYERS_DATA_ENABLED:
        return {"started": False, "status": "DISABLED", "reason": "FYERS_DATA_ENABLED is false."}
    auth = get_auth_status(db, s)
    if not auth["authenticated"]:
        return {"started": False, "status": "UNAUTHENTICATED", "reason": "Complete FYERS OAuth authentication first."}

    existing_running = db.execute(
        select(LiveIngestionJob).where(LiveIngestionJob.status == "RUNNING").limit(1)
    ).scalar_one_or_none()
    if existing_running is not None or _WORKER_MANAGER.is_running():
        return {
            "started": False,
            "status": "ALREADY_RUNNING",
            "job_uid": existing_running.job_uid if existing_running else None,
            "reason": "A live ingestion job is already active.",
        }

    syms = symbols or ["NSE:NIFTY50-INDEX", "NSE:INDIAVIX-INDEX"]
    ReadOnlyFyersWSClient(settings=s).validate_subscription_budget(syms)

    job_uid = f"live_{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc)
    job = LiveIngestionJob(
        job_uid=job_uid,
        job_type="LIVE_MARKET_STREAM",
        status="RUNNING",
        symbols_count=len(syms),
        started_at=now,
        last_heartbeat_at=now,
    )
    db.add(job)
    db.commit()

    if spawn_worker:
        _WORKER_MANAGER.start_background(job_uid, syms)
    return {"started": True, "job_uid": job_uid, "status": "RUNNING", "symbols": syms}


def stop_live_ingestion_jobs(db: Session) -> dict[str, Any]:
    _WORKER_MANAGER.stop_background()
    rows = list(db.execute(select(LiveIngestionJob).where(LiveIngestionJob.status == "RUNNING")).scalars().all())
    now = datetime.now(timezone.utc)
    for r in rows:
        r.status = "STOPPED"
        r.completed_at = now
    db.add(
        LiveFeedHealth(
            provider="fyers",
            feed_status="DISCONNECTED",
            ws_connected=False,
            recorded_at=now,
        )
    )
    db.commit()
    return {"stopped": True, "stopped_jobs_count": len(rows)}


def trigger_historical_catchup_sync(
    db: Session,
    *,
    symbols: list[str] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    settings: Settings | None = None,
    http_client: Any = None,
) -> dict[str, Any]:
    s = settings or get_settings()
    auth = get_auth_status(db, s)
    if not s.FYERS_DATA_ENABLED or not auth["authenticated"]:
        return {
            "started": False,
            "status": "SKIPPED_NOT_AUTHENTICATED",
            "reason": "FYERS_DATA_ENABLED=true and valid FYERS authentication required for historical catch-up.",
        }

    syms = symbols or ["NSE:NIFTY50-INDEX", "NSE:INDIAVIX-INDEX"]
    end_d = end_date or date.today()
    start_d = start_date or (end_d - timedelta(days=3))
    job_uid = f"sync_{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc)
    job = LiveIngestionJob(
        job_uid=job_uid,
        job_type="HISTORICAL_CATCHUP_SYNC",
        status="RUNNING",
        symbols_count=len(syms),
        started_at=now,
    )
    db.add(job)
    db.commit()

    provider = get_fyers_client(db=db, http_client=http_client, settings=s)
    candles_persisted = 0
    try:
        for sym in syms:
            inst = db.execute(select(Instrument).where(Instrument.symbol == sym).limit(1)).scalar_one_or_none()
            if inst is None:
                continue
            res = provider.get_historical_candles(symbol=sym, timeframe="5m", start_date=start_d, end_date=end_d)
            for c in res.items:
                stmt = (
                    pg_insert(MarketCandle)
                    .values(
                        instrument_id=inst.id,
                        timeframe="5m",
                        timestamp=c.timestamp,
                        open=c.open,
                        high=c.high,
                        low=c.low,
                        close=c.close,
                        volume=c.volume,
                        open_interest=c.open_interest,
                        provider="fyers",
                        source_version="FYERS_HIST_SYNC_V3",
                        quality_status="VALID",
                    )
                    .on_conflict_do_nothing(constraint="uq_market_candles_inst_tf_ts_prov")
                )
                ins = db.execute(stmt)
                candles_persisted += int(ins.rowcount or 0)
        job.candles_persisted = candles_persisted
        job.status = "COMPLETED"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        return {
            "started": True,
            "job_uid": job_uid,
            "status": "COMPLETED",
            "candles_persisted": candles_persisted,
        }
    except Exception as exc:
        job.status = "FAILED"
        job.error_details = str(exc)
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        return {
            "started": False,
            "job_uid": job_uid,
            "status": "FAILED",
            "reason": str(exc),
        }
