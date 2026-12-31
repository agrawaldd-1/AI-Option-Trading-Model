import threading
import time as pytime
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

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
from app.services.broker.fyers.token_manager import get_active_token_session
from app.services.broker.fyers.websocket_client import ReadOnlyFyersWSClient
from app.services.live_data.candle_aggregator import (
    LiveCandleAggregator,
    _resolve_instrument,
    aggregate_higher_timeframes_from_5m,
    persist_completed_candle,
)
from app.services.live_data.gap_recovery import record_detected_gap, recover_gaps_from_provider
from app.services.live_data.option_recorder import record_live_option_quote
from app.services.live_data.tick_processor import LiveTickProcessor
from app.services.live_data.shadow_inference import run_shadow_ml_inference
from app.services.notifications.telegram import get_telegram_notifier
from app.services.live_data.upstream_pipeline import (
    initialize_live_upstream_warmup,
    run_upstream_analysis_for_completed_candle,
)

IST = ZoneInfo("Asia/Kolkata")


class LiveIngestionWorkerManager:
    """
    Managed background WebSocket ingestion worker backed by the official
    FyersDataSocket SDK callback path, with concurrent-job protection,
    ack verification, bounded reconnects, token expiry/revocation checks,
    stale-feed detection, and session-end finalization.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._active_job_uid: str | None = None
        self._active_settings: Settings | None = None

    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def start_background(self, job_uid: str, symbols: list[str], settings: Settings | None = None) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop_event.clear()
            self._active_job_uid = job_uid
            self._active_settings = settings
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(job_uid, symbols, settings),
                daemon=True,
                name=f"live-ingestion-{job_uid}",
            )
            self._thread.start()
            return True

    def stop_background(self, timeout_sec: float = 5.0) -> None:
        with self._lock:
            self._stop_event.set()
            t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout_sec)
        with self._lock:
            self._thread = None
            self._active_job_uid = None

    def _run_loop(self, job_uid: str, symbols: list[str], settings: Settings | None = None) -> None:
        db = SessionLocal()
        s = settings or get_settings()
        ws_client = ReadOnlyFyersWSClient(max_queue_size=10000, db=db, settings=s)
        tick_proc = LiveTickProcessor()
        agg = LiveCandleAggregator()
        ws_sess: WebSocketSessionRecord | None = None
        max_reconnects = 5
        stale_sec = 45.0

        try:
            ws_client.start_sdk_stream(symbols, data_type="SymbolUpdate")
            # Wait up to 15s for genuine auth + subscription acknowledgements before reporting STREAMING
            ack_deadline = pytime.monotonic() + 15.0
            while pytime.monotonic() < ack_deadline and not self._stop_event.is_set():
                if ws_client.auth_acknowledged and ws_client.subscription_acknowledged:
                    break
                if ws_client.sdk_errors:
                    raise RuntimeError(f"SDK_HANDSHAKE_ERROR:{ws_client.sdk_errors[-1]}")
                pytime.sleep(0.1)

            if not (ws_client.auth_acknowledged and ws_client.subscription_acknowledged):
                raise TimeoutError("FYERS_SDK_ACK_TIMEOUT")

            ws_sess = WebSocketSessionRecord(
                session_uid=f"ws_{uuid.uuid4().hex[:12]}",
                status="STREAMING",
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

            try:
                initialize_live_upstream_warmup(db, as_of_timestamp=datetime.now(timezone.utc))
            except Exception:
                db.rollback()

            if s.PAPER_TRADING_ENABLED:
                from app.services.paper_trading.lifecycle_and_reconciliation import _PAPER_MONITOR_WORKER

                _PAPER_MONITOR_WORKER.start(SessionLocal, settings=s)

            last_overflow_seen = 0
            while not self._stop_event.is_set():
                # 1. Token expiry/revocation check
                if get_active_token_session(db) is None and not s.FYERS_ACCESS_TOKEN.strip():
                    job = db.execute(select(LiveIngestionJob).where(LiveIngestionJob.job_uid == job_uid)).scalar_one_or_none()
                    if job is not None and job.status == "RUNNING":
                        job.status = "STOPPED"
                        job.error_details = "TOKEN_EXPIRED_OR_REVOKED"
                        job.completed_at = datetime.now(timezone.utc)
                        db.commit()
                    break

                # 2. Drain callback-driven queue
                if ws_client.queue_depth() > 0:
                    process_queued_ticks(
                        db,
                        job_uid=job_uid,
                        ws_client=ws_client,
                        tick_proc=tick_proc,
                        agg=agg,
                        ws_sess=ws_sess,
                    )
                else:
                    pytime.sleep(0.1)

                # 3. Overflow -> mark candle gap
                if ws_client.overflow_count > last_overflow_seen:
                    last_overflow_seen = ws_client.overflow_count
                    now_utc = datetime.now(timezone.utc)
                    for sym in symbols:
                        agg.mark_interval_disconnected(sym, now_utc - timedelta(seconds=5), now_utc)
                        record_detected_gap(db, instrument_symbol=sym, timeframe="5m", gap_start=now_utc - timedelta(seconds=5), gap_end=now_utc)

                # 4. Stale feed / disconnect detection -> bounded reconnect + volume baseline reset
                now_utc = datetime.now(timezone.utc)
                stale = (
                    ws_client.last_heartbeat_at is not None
                    and (now_utc - ws_client.last_heartbeat_at).total_seconds() > stale_sec
                )
                if not ws_client.connected or ws_client.sdk_errors or stale:
                    if ws_client.reconnect_count >= max_reconnects:
                        raise RuntimeError("MAX_RECONNECTS_EXCEEDED")
                    gap_start = ws_client.last_heartbeat_at or now_utc
                    get_telegram_notifier().notify_event(
                        "WS_DISCONNECT",
                        {"job_uid": job_uid, "reconnect_count": ws_client.reconnect_count, "stale": stale},
                        dedup_key=f"WS_DISCONNECT:{job_uid}",
                    )
                    for sym in symbols:
                        agg.mark_interval_disconnected(sym, gap_start, now_utc)
                        record_detected_gap(db, instrument_symbol=sym, timeframe="5m", gap_start=gap_start, gap_end=now_utc)
                    tick_proc.reset_volume_baseline()
                    delay = ws_client.next_reconnect_delay()
                    pytime.sleep(min(delay, 5.0))
                    ws_client.sdk_errors.clear()
                    ws_client.reconnect_count += 1
                    ws_client.reset_acknowledgements()
                    try:
                        if ws_client._ws._sdk_socket is not None:
                            ws_client._ws._sdk_socket.close_connection()
                    except Exception:
                        pass
                    ws_client.start_sdk_stream(symbols, data_type="SymbolUpdate")
                    re_ack_deadline = pytime.monotonic() + 15.0
                    while pytime.monotonic() < re_ack_deadline and not self._stop_event.is_set():
                        if ws_client.auth_acknowledged and ws_client.subscription_acknowledged:
                            break
                        if ws_client.sdk_errors:
                            raise RuntimeError(f"SDK_RECONNECT_ERROR:{ws_client.sdk_errors[-1]}")
                        pytime.sleep(0.1)
                    if not (ws_client.auth_acknowledged and ws_client.subscription_acknowledged):
                        raise TimeoutError("FYERS_SDK_RECONNECT_ACK_TIMEOUT")
                    ws_sess.status = "RECONNECTED"
                    db.commit()
                    get_telegram_notifier().notify_event(
                        "WS_RECONNECT",
                        {"job_uid": job_uid, "reconnect_count": ws_client.reconnect_count},
                        dedup_key=f"WS_RECONNECT:{job_uid}",
                    )
                    try:
                        recover_gaps_from_provider(db, provider=get_fyers_client(db=db, settings=s))
                    except Exception:
                        pass

                # 5. Session-end finalization at >= 15:30 IST
                ist_now = now_utc.astimezone(IST)
                if ist_now.time() >= time(15, 30):
                    for sym in symbols:
                        fin = agg.finalize_session_end(sym, ist_now.date(), finalized_at=now_utc)
                        if fin is not None and fin.get("completed"):
                            persist_completed_candle(db, fin)

        except Exception as exc:
            job = db.execute(select(LiveIngestionJob).where(LiveIngestionJob.job_uid == job_uid)).scalar_one_or_none()
            now = datetime.now(timezone.utc)
            if job is not None and job.status == "RUNNING":
                job.status = "FAILED"
                job.error_details = f"WORKER_ERROR:{exc}"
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
            get_telegram_notifier().notify_event(
                "WORKER_CRASH",
                {"job_uid": job_uid, "error": str(exc)[:300]},
                dedup_key=f"WORKER_CRASH:{job_uid}",
            )
        finally:
            try:
                from app.services.paper_trading.lifecycle_and_reconciliation import _PAPER_MONITOR_WORKER

                _PAPER_MONITOR_WORKER.stop(timeout_sec=2.0)
            except Exception:
                pass
            try:
                if ws_client._ws._sdk_socket is not None:
                    ws_client._ws._sdk_socket.close_connection()
            except Exception:
                pass
            if ws_sess is not None:
                ws_sess.status = "CLOSED"
                ws_sess.ended_at = datetime.now(timezone.utc)
                db.commit()
            db.close()


_WORKER_MANAGER = LiveIngestionWorkerManager()


def _session_5m_bars_for_htf(
    db: Session,
    *,
    symbol: str,
    as_of_5m_ts: datetime,
) -> list[dict[str, Any]]:
    """Load current NSE session's completed VALID 5m bars from DB for causal 15m/1h/1d aggregation."""
    inst = _resolve_instrument(db, symbol)
    if inst is None:
        return []
    ts_utc = as_of_5m_ts.astimezone(timezone.utc) if as_of_5m_ts.tzinfo else as_of_5m_ts.replace(tzinfo=timezone.utc)
    sess_date = ts_utc.astimezone(IST).date()
    sess_start_utc = datetime.combine(sess_date, time(9, 15), tzinfo=IST).astimezone(timezone.utc)
    rows = db.execute(
        select(
            MarketCandle.timestamp,
            MarketCandle.available_at,
            MarketCandle.open,
            MarketCandle.high,
            MarketCandle.low,
            MarketCandle.close,
            MarketCandle.volume,
            MarketCandle.open_interest,
        )
        .where(
            MarketCandle.instrument_id == inst.id,
            MarketCandle.timeframe == "5m",
            MarketCandle.quality_status == "VALID",
            MarketCandle.timestamp >= sess_start_utc,
            MarketCandle.timestamp <= ts_utc,
        )
        .order_by(MarketCandle.timestamp.asc())
        .limit(80)
    ).all()
    return [
        {
            "symbol": symbol,
            "timeframe": "5m",
            "timestamp": r[0],
            "available_at": r[1] or (r[0] + timedelta(minutes=5)),
            "open": float(r[2]),
            "high": float(r[3]),
            "low": float(r[4]),
            "close": float(r[5]),
            "volume": int(r[6] or 0),
            "volume_available": bool(r[6] and int(r[6]) > 0),
            "open_interest": r[7],
            "completed": True,
            "quality_status": "VALID",
        }
        for r in rows
    ]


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
    accepted = 0
    candles = 0
    quotes_inserted = 0
    quotes_dup = 0
    quotes_rejected = 0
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
            provider_sequence=raw.get("provider_sequence"),
        )
        if not res["accepted"]:
            continue
        accepted += 1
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
            persisted_5m = persist_completed_candle(db, completed_5m)
            if persisted_5m:
                candles += 1
                if sym in ("NSE:NIFTY50-INDEX", "NSE:INDIAVIX-INDEX"):
                    try:
                        run_upstream_analysis_for_completed_candle(
                            db,
                            candle_timestamp=completed_5m["timestamp"],
                            timeframe="5m",
                            candle_available_at=completed_5m.get("available_at"),
                            symbol=sym,
                        )
                    except Exception:
                        db.rollback()
            htf_source_bars = _session_5m_bars_for_htf(
                db, symbol=sym, as_of_5m_ts=completed_5m["timestamp"]
            ) or [b for b in agg.completed if b["symbol"] == sym]
            for tf in ("15m", "1h", "1d"):
                htf_bars = aggregate_higher_timeframes_from_5m(htf_source_bars, tf)
                for hb in htf_bars:
                    if persist_completed_candle(db, hb):
                        candles += 1
                        if sym in ("NSE:NIFTY50-INDEX", "NSE:INDIAVIX-INDEX"):
                            try:
                                run_upstream_analysis_for_completed_candle(
                                    db,
                                    candle_timestamp=hb["timestamp"],
                                    timeframe=tf,
                                    candle_available_at=hb.get("available_at"),
                                    symbol=sym,
                                )
                            except Exception:
                                db.rollback()
            if persisted_5m and sym == "NSE:NIFTY50-INDEX" and get_settings().LIVE_PIPELINE_INFERENCE_ENABLED:
                try:
                    inf_res = run_shadow_ml_inference(
                        db,
                        as_of_timestamp=datetime.now(timezone.utc),
                        candle_timestamp=completed_5m["timestamp"],
                        live_upstream_mode=True,
                        persist_audit=True,
                    )
                    decision = inf_res.get("decision")
                    if decision in ("BUY_CE", "BUY_PE"):
                        get_telegram_notifier().notify_event(
                            "SHADOW_SIGNAL",
                            {
                                "spot_price": completed_5m.get("close"),
                                "strategy": inf_res.get("strategy_name", "N/A"),
                                "direction": decision.replace("_", " "),
                                "raw_score": inf_res.get("raw_movement_score"),
                                "valid_features": inf_res.get("valid_feature_count", 99),
                                "data_quality": "VALID",
                            },
                            dedup_key=f"SHADOW_SIGNAL:{completed_5m['timestamp'].isoformat()}",
                        )
                    elif decision == "REJECTED":
                        get_telegram_notifier().notify_event(
                            "CRITICAL_FEATURE_FAILURE",
                            {
                                "candle_ts": completed_5m["timestamp"].isoformat(),
                                "reasons": ",".join(inf_res.get("rejection_reasons") or []),
                            },
                            dedup_key="CRITICAL_FEATURE_FAILURE",
                        )
                    elif decision in ("BUY_CE", "BUY_PE") and get_settings().PAPER_TRADING_ENABLED and get_settings().PAPER_SESSION_AUTHORIZED:
                        from app.services.paper_trading.automation import process_live_shadow_to_paper_entry

                        process_live_shadow_to_paper_entry(db, inf_res=inf_res, as_of_timestamp=datetime.now(timezone.utc))
                except Exception:
                    pass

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
                    local_sequence=res.get("local_sequence"),
                    provider_sequence=res.get("provider_sequence"),
                )
                if q_res.get("inserted"):
                    quotes_inserted += 1
                    if get_settings().PAPER_TRADING_ENABLED:
                        try:
                            from app.services.paper_trading.position_monitor import monitor_open_positions

                            monitor_open_positions(db, as_of_timestamp=datetime.now(timezone.utc), feed_connected=ws_client.connected)
                        except Exception:
                            pass
                elif q_res.get("duplicate"):
                    quotes_dup += 1
                elif q_res.get("rejected"):
                    quotes_rejected += 1

    now = datetime.now(timezone.utc)
    job.events_received += events
    job.candles_persisted += candles
    job.quotes_persisted += quotes_inserted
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
                feed_status="STREAMING" if ws_client.connected else "CONNECTING",
                ws_connected=ws_client.connected,
                last_event_at=last_event_ts,
                delay_seconds=delay,
                reconnect_count=ws_client.reconnect_count,
                recorded_at=now,
            )
        )
    db.commit()
    return {
        "events": events,
        "accepted": accepted,
        "candles": candles,
        "quotes": quotes_inserted,
        "quotes_duplicate": quotes_dup,
        "quotes_rejected": quotes_rejected,
        "overflows": ws_client.overflow_count,
    }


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

    if _WORKER_MANAGER.is_running():
        return {
            "started": False,
            "status": "PREVIOUS_WORKER_THREAD_STILL_ALIVE",
            "reason": "Previous worker thread is still shutting down; refusing restart.",
        }

    if spawn_worker:
        started_bg = _WORKER_MANAGER.start_background(job_uid, syms, settings=s)
        if not started_bg:
            return {
                "started": False,
                "status": "PREVIOUS_WORKER_THREAD_STILL_ALIVE",
                "reason": "Previous worker thread is still active.",
            }
    get_telegram_notifier().notify_event(
        "MARKET_SESSION_STARTED",
        {"job_uid": job_uid, "symbols_count": len(syms)},
        dedup_key=f"MARKET_SESSION_STARTED:{job_uid}",
    )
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
                        available_at=c.timestamp + timedelta(minutes=5),
                    )
                    .on_conflict_do_nothing(constraint="uq_market_candles_inst_tf_ts_prov")
                    .returning(MarketCandle.id)
                )
                if db.execute(stmt).scalar_one_or_none() is not None:
                    candles_persisted += 1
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
