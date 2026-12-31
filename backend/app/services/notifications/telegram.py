from __future__ import annotations

import queue
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.models.live_data import DataGapRecord, LiveFeedHealth, LiveIngestionJob
from app.models.market_candle import MarketCandle
from app.models.ml import MLResearchDecisionLog
from app.services.broker.fyers.authentication import get_auth_status

logger = get_logger(__name__)
IST = ZoneInfo("Asia/Kolkata")
FROZEN_THRESHOLD = 0.35357199572141323
_PROCESS_START_UTC = datetime.now(timezone.utc)

TELEGRAM_EVENTS: tuple[str, ...] = (
    "SYSTEM_STARTUP",
    "PRE_MARKET_READINESS",
    "FYERS_AUTH_SUCCESS",
    "FYERS_AUTH_REQUIRED",
    "WARMUP_COMPLETED",
    "MARKET_SESSION_STARTED",
    "SHADOW_SIGNAL",
    "CRITICAL_FEATURE_FAILURE",
    "WS_DISCONNECT",
    "WS_RECONNECT",
    "DATA_GAP",
    "WORKER_CRASH",
    "WORKER_RECOVERY",
    "RESOURCE_EXHAUSTION_WARNING",
    "DB_CAPACITY_WARNING",
    "END_OF_SESSION_SUMMARY",
    "CLEAN_SHUTDOWN",
)

_BOT_TOKEN_RE = re.compile(r"(?:bot)?\b\d{6,}:[A-Za-z0-9_-]{20,}\b")
_DB_URL_CREDS_RE = re.compile(r"(postgres(?:ql)?(?:\+\w+)?://[^:\s]+:)([^@\s]+)(@)")


def redact_secrets(text: str, settings: Settings | None = None) -> str:
    """Redact bot tokens, chat IDs, database credentials, and broker secrets from text."""
    if not text:
        return text
    s = settings or get_settings()
    out = _BOT_TOKEN_RE.sub("[REDACTED_TELEGRAM_TOKEN]", str(text))
    out = _DB_URL_CREDS_RE.sub(r"\1[REDACTED]\3", out)
    for secret in (
        s.TELEGRAM_BOT_TOKEN,
        s.TELEGRAM_CHAT_ID,
        s.TELEGRAM_WEBHOOK_SECRET,
        s.FYERS_SECRET_KEY,
        s.FYERS_ACCESS_TOKEN,
        s.FYERS_TOKEN_ENCRYPTION_KEY,
        s.RISK_OPERATOR_API_KEY,
        s.SECRET_KEY,
    ):
        if secret and len(secret) >= 4:
            out = out.replace(secret, "[REDACTED]")
    return out


def _ist_str(ts: datetime | None = None) -> str:
    dt = ts or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S IST")


def format_telegram_event(event_type: str, payload: dict[str, Any] | None = None) -> str:
    """Format a research-only Telegram alert for one of the 17 supported event types."""
    p = payload or {}
    if event_type == "SHADOW_SIGNAL":
        return "\n".join(
            [
                "NIFTY AI — SHADOW SIGNAL",
                "RESEARCH ONLY",
                "SHADOW INFERENCE",
                "NO PAPER OR REAL ORDER EXECUTED",
                "",
                f"Time: {p.get('time_ist') or _ist_str()}",
                f"NIFTY: {p.get('spot_price', 'N/A')}",
                f"Strategy: {p.get('strategy', 'N/A')}",
                f"Direction: {p.get('direction', 'NO TRADE')}",
                f"ML raw movement score: {p.get('raw_score', 'N/A')}",
                f"Frozen threshold: {p.get('threshold', FROZEN_THRESHOLD)}",
                f"Feature coverage: {p.get('valid_features', 0)}/99",
                f"Data quality: {p.get('data_quality', 'UNKNOWN')}",
                "Execution: DISABLED",
            ]
        )

    lines = [
        f"NIFTY AI — {event_type.replace('_', ' ')}",
        "RESEARCH ONLY | Execution: DISABLED",
        f"Time: {p.get('time_ist') or _ist_str()}",
    ]
    for key, val in p.items():
        if key == "time_ist":
            continue
        lines.append(f"{key}: {val}")
    return "\n".join(lines)


class TelegramNotifier:
    """Non-blocking, rate-limited, deduplicated, failure-isolated Telegram notifier."""

    def __init__(self, settings: Settings | None = None, http_client: httpx.Client | None = None) -> None:
        self._settings = settings
        self._http_client = http_client
        self._lock = threading.Lock()
        self._queue: queue.Queue[tuple[str, str, str | None]] = queue.Queue(maxsize=256)
        self._worker: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._recent_dedup: dict[str, float] = {}
        self._sent_timestamps: deque[float] = deque()
        self._command_timestamps: dict[str, deque[float]] = {}
        self.sent_count = 0
        self.suppressed_count = 0
        self.failed_count = 0
        self.last_error: str | None = None

    def _cfg(self) -> Settings:
        return self._settings or get_settings()

    def allowed_chat_ids(self, settings: Settings | None = None) -> set[str]:
        s = settings or self._cfg()
        allowed = {str(c).strip() for c in s.TELEGRAM_ALLOWED_CHAT_IDS if str(c).strip()}
        if s.TELEGRAM_CHAT_ID.strip():
            allowed.add(s.TELEGRAM_CHAT_ID.strip())
        return allowed

    def allowed_user_ids(self, settings: Settings | None = None) -> set[str]:
        s = settings or self._cfg()
        return {str(u).strip() for u in getattr(s, "TELEGRAM_ALLOWED_USER_IDS", []) if str(u).strip()}

    def is_authorized_chat(self, chat_id: str | int, settings: Settings | None = None) -> bool:
        return str(chat_id).strip() in self.allowed_chat_ids(settings)

    def is_authorized_sender(
        self,
        chat_id: str | int,
        *,
        sender_id: str | int | None = None,
        chat_type: str | None = None,
        settings: Settings | None = None,
    ) -> tuple[bool, str | None]:
        s = settings or self._cfg()
        if not self.is_authorized_chat(chat_id, s):
            if chat_type in ("group", "supergroup", "channel"):
                return False, "Unauthorized group or channel."
            return False, "Unauthorized chat ID."
        allowed_users = self.allowed_user_ids(s)
        if allowed_users:
            if sender_id is None or str(sender_id).strip() not in allowed_users:
                return False, "Unauthorized sender identity."
        return True, None

    def check_command_rate_limit(self, chat_id: str | int, settings: Settings | None = None) -> bool:
        s = settings or self._cfg()
        key = str(chat_id).strip()
        now = time.monotonic()
        with self._lock:
            dq = self._command_timestamps.setdefault(key, deque())
            while dq and (now - dq[0]) >= 60.0:
                dq.popleft()
            if len(dq) >= s.TELEGRAM_RATE_LIMIT_PER_MIN:
                return False
            dq.append(now)
            return True

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return
            self._stop_event.clear()
            self._worker = threading.Thread(target=self._drain_loop, daemon=True, name="telegram-notifier")
            self._worker.start()

    def _drain_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                text, chat_id, dedup_key = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                self.send_message(text, chat_id=chat_id, dedup_key=dedup_key)
            except Exception as exc:  # pragma: no cover - defensive isolation
                logger.warning("Telegram background send failed: %s", redact_secrets(str(exc), self._cfg()))
            finally:
                self._queue.task_done()

    def _should_suppress(self, dedup_key: str | None, now: float, s: Settings) -> bool:
        if dedup_key and s.TELEGRAM_DEDUP_WINDOW_SEC > 0:
            last = self._recent_dedup.get(dedup_key)
            if last is not None and (now - last) < s.TELEGRAM_DEDUP_WINDOW_SEC:
                return True
        while self._sent_timestamps and (now - self._sent_timestamps[0]) >= 60.0:
            self._sent_timestamps.popleft()
        if len(self._sent_timestamps) >= s.TELEGRAM_RATE_LIMIT_PER_MIN:
            return True
        return False

    def send_message(
        self,
        text: str,
        *,
        chat_id: str | None = None,
        dedup_key: str | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """Synchronously send a Telegram message with bounded retries and failure isolation."""
        s = self._cfg()
        if not s.TELEGRAM_ALERTS_ENABLED and not force:
            return {"sent": False, "reason": "TELEGRAM_ALERTS_DISABLED"}
        if not s.TELEGRAM_BOT_TOKEN or not (chat_id or s.TELEGRAM_CHAT_ID):
            return {"sent": False, "reason": "TELEGRAM_CREDENTIALS_MISSING"}

        target_chat = (chat_id or s.TELEGRAM_CHAT_ID).strip()
        if not self.is_authorized_chat(target_chat, s):
            return {"sent": False, "reason": "UNAUTHORIZED_CHAT_ID"}

        now = time.monotonic()
        with self._lock:
            if not force and self._should_suppress(dedup_key, now, s):
                self.suppressed_count += 1
                return {"sent": False, "reason": "SUPPRESSED_DEDUP_OR_RATE_LIMIT"}

        safe_text = redact_secrets(text, s)[:4000]
        url = f"https://api.telegram.org/bot{s.TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {"chat_id": target_chat, "text": safe_text, "disable_web_page_preview": True}

        attempts = s.TELEGRAM_MAX_RETRIES + 1
        for attempt in range(attempts):
            try:
                if self._http_client is not None:
                    resp = self._http_client.post(url, json=payload, timeout=float(s.TELEGRAM_REQUEST_TIMEOUT))
                else:
                    with httpx.Client(timeout=float(s.TELEGRAM_REQUEST_TIMEOUT), verify=True) as client:
                        resp = client.post(url, json=payload)
                if resp.status_code == 200 and resp.json().get("ok"):
                    with self._lock:
                        now_ok = time.monotonic()
                        self.sent_count += 1
                        self._sent_timestamps.append(now_ok)
                        if dedup_key:
                            self._recent_dedup[dedup_key] = now_ok
                        self.last_error = None
                    return {"sent": True, "status_code": 200}
                retry_after: float | None = None
                if resp.status_code == 429:
                    hdr_ra = resp.headers.get("Retry-After")
                    if hdr_ra:
                        try:
                            retry_after = max(1.0, min(float(hdr_ra), 300.0))
                        except ValueError:
                            retry_after = None
                    if retry_after is None:
                        try:
                            ra_body = resp.json().get("parameters", {}).get("retry_after")
                            if ra_body is not None:
                                retry_after = max(1.0, min(float(ra_body), 300.0))
                        except Exception:
                            retry_after = None
                    if retry_after is None:
                        retry_after = 30.0
                    with self._lock:
                        self.failed_count += 1
                        self.last_error = f"HTTP_429 (retry_after={retry_after}s)"
                    return {"sent": False, "reason": "HTTP_429", "retry_after_seconds": retry_after}
                err = f"HTTP_{resp.status_code}"
            except Exception as exc:
                err = redact_secrets(str(exc), s)

            if attempt < attempts - 1:
                time.sleep(min(0.5 * (2**attempt), 4.0))
            else:
                with self._lock:
                    self.failed_count += 1
                    self.last_error = err
                logger.warning("Telegram delivery failed after %d attempts: %s", attempts, err)
                return {"sent": False, "reason": err}
        return {"sent": False, "reason": "UNKNOWN"}

    def notify_event(
        self,
        event_type: str,
        payload: dict[str, Any] | None = None,
        *,
        dedup_key: str | None = None,
    ) -> bool:
        """Queue a non-blocking Telegram event notification. Never raises."""
        s = self._cfg()
        if not s.TELEGRAM_ALERTS_ENABLED or not s.TELEGRAM_BOT_TOKEN or not s.TELEGRAM_CHAT_ID:
            return False
        text = format_telegram_event(event_type, payload)
        try:
            self._ensure_worker()
            self._queue.put_nowait((text, s.TELEGRAM_CHAT_ID, dedup_key or event_type))
            return True
        except queue.Full:
            with self._lock:
                self.suppressed_count += 1
            return False
        except Exception:
            return False

    def status_snapshot(self) -> dict[str, Any]:
        s = self._cfg()
        return {
            "alerts_enabled": s.TELEGRAM_ALERTS_ENABLED,
            "bot_token_configured": bool(s.TELEGRAM_BOT_TOKEN),
            "chat_id_configured": bool(s.TELEGRAM_CHAT_ID),
            "allowed_chat_count": len(self.allowed_chat_ids(s)),
            "sent_count": self.sent_count,
            "suppressed_count": self.suppressed_count,
            "failed_count": self.failed_count,
            "last_error": self.last_error,
            "queue_size": self._queue.qsize(),
        }


_NOTIFIER_SINGLETON: TelegramNotifier | None = None


def get_telegram_notifier() -> TelegramNotifier:
    global _NOTIFIER_SINGLETON
    if _NOTIFIER_SINGLETON is None:
        _NOTIFIER_SINGLETON = TelegramNotifier()
    return _NOTIFIER_SINGLETON


def handle_telegram_command(
    db: Session,
    *,
    chat_id: str | int,
    text: str,
    sender_id: str | int | None = None,
    chat_type: str | None = None,
    enforce_rate_limit: bool = False,
    settings: Settings | None = None,
    notifier: TelegramNotifier | None = None,
) -> dict[str, Any]:
    """Handle read-only Telegram commands for authorized chat IDs and senders only."""
    s = settings or get_settings()
    n = notifier or get_telegram_notifier()
    auth_ok, auth_err = n.is_authorized_sender(chat_id, sender_id=sender_id, chat_type=chat_type, settings=s)
    if not auth_ok:
        return {"authorized": False, "reply": auth_err or "Unauthorized."}
    cmd = (text or "").strip().split()[0].split("@")[0].lower() if (text or "").strip() else ""
    if enforce_rate_limit and not n.check_command_rate_limit(chat_id, s):
        return {"authorized": True, "command": cmd, "rate_limited": True, "reply": "Command rate limit exceeded. Please wait before retrying."}
    alias_map = {
        "/portfolio": "/paper_account",
        "/positions": "/paper_positions",
        "/trades": "/paper_trades",
        "/reconciliation": "/paper_recon",
        "/session": "/paper_status",
    }
    resolved_cmd = alias_map.get(cmd, cmd)
    if resolved_cmd == "/status":
        running = db.execute(select(func.count(LiveIngestionJob.id)).where(LiveIngestionJob.status == "RUNNING")).scalar() or 0
        reply = (
            f"NIFTY AI Status (RESEARCH ONLY)\n"
            f"Env: {s.APP_ENV} | Execution: DISABLED\n"
            f"LIVE_TRADING_ENABLED={s.LIVE_TRADING_ENABLED}\n"
            f"FYERS_DATA_ENABLED={s.FYERS_DATA_ENABLED}\n"
            f"LIVE_PIPELINE_INFERENCE_ENABLED={s.LIVE_PIPELINE_INFERENCE_ENABLED}\n"
            f"Running workers: {running}"
        )
    elif resolved_cmd == "/model":
        reply = (
            "Model: full_99_baseline_control_binary_lr_906a5473\n"
            "Policy: 11d5.1.0 | Features: 99 | Horizon: 15m\n"
            f"Frozen threshold: {FROZEN_THRESHOLD}\n"
            "Mode: RESEARCH SHADOW ONLY"
        )
    elif resolved_cmd == "/market":
        latest = db.execute(select(MarketCandle).where(MarketCandle.timeframe == "5m").order_by(MarketCandle.timestamp.desc()).limit(1)).scalar_one_or_none()
        auth = get_auth_status(db, s)
        reply = (
            f"FYERS Authenticated: {auth.get('authenticated', False)}\n"
            f"Latest 5m candle: {latest.timestamp.isoformat() if latest else 'NONE'} "
            f"(close={latest.close if latest else 'N/A'})"
        )
    elif resolved_cmd == "/signals":
        rows = list(db.execute(select(MLResearchDecisionLog).where(MLResearchDecisionLog.mode == "LIVE_SHADOW").order_by(MLResearchDecisionLog.id.desc()).limit(3)).scalars().all())
        if not rows:
            reply = "No LIVE_SHADOW decisions recorded yet."
        else:
            lines = ["Latest LIVE_SHADOW decisions (RESEARCH ONLY):"]
            for r in rows:
                lines.append(f"- {r.decision_timestamp.isoformat()} | {r.decision} | raw={r.raw_movement_score}")
            reply = "\n".join(lines)
    elif resolved_cmd == "/health":
        latest_h = db.execute(select(LiveFeedHealth).order_by(LiveFeedHealth.id.desc()).limit(1)).scalar_one_or_none()
        reply = (
            f"Feed status: {latest_h.feed_status if latest_h else 'UNKNOWN'}\n"
            f"WS connected: {latest_h.ws_connected if latest_h else False}\n"
            f"Execution: DISABLED"
        )
    elif resolved_cmd == "/errors":
        gaps = db.execute(select(func.count(DataGapRecord.id))).scalar() or 0
        failed_jobs = db.execute(select(func.count(LiveIngestionJob.id)).where(LiveIngestionJob.status == "FAILED")).scalar() or 0
        reply = f"Data gaps recorded: {gaps}\nFailed jobs: {failed_jobs}\nNotifier errors: {n.failed_count}"
    elif resolved_cmd == "/report":
        total_shadow = db.execute(select(func.count(MLResearchDecisionLog.id)).where(MLResearchDecisionLog.mode == "LIVE_SHADOW")).scalar() or 0
        reply = f"LIVE_SHADOW audit rows: {total_shadow}\nPaper/Real Orders: 0 (DISABLED)"
    elif resolved_cmd == "/uptime":
        uptime_sec = int((datetime.now(timezone.utc) - _PROCESS_START_UTC).total_seconds())
        reply = f"Process uptime: {uptime_sec}s | Started: {_ist_str(_PROCESS_START_UTC)}"
    elif resolved_cmd == "/paper_status":
        from app.models.paper_trading import PaperAccount, PaperPosition, PaperSession

        today_ist = datetime.now(timezone.utc).astimezone(IST).date()
        acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == "PAPER_DEFAULT")).scalar_one_or_none()
        sess = db.execute(select(PaperSession).where(PaperSession.account_uid == "PAPER_DEFAULT", PaperSession.session_date_ist == today_ist)).scalar_one_or_none()
        open_cnt = db.execute(select(func.count(PaperPosition.id)).where(PaperPosition.status.in_(("OPEN", "PENDING_EXIT")))).scalar() or 0
        unres_cnt = db.execute(select(func.count(PaperPosition.id)).where(PaperPosition.status == "UNRESOLVED_EXIT")).scalar() or 0
        exp_str = sess.expires_at.astimezone(IST).strftime("%H:%M:%S IST") if (sess and sess.expires_at) else "N/A"
        reply = (
            f"Paper Trading Status (PAPER TRADE — SIMULATED EXECUTION ONLY)\n"
            f"PAPER_TRADING_ENABLED={s.PAPER_TRADING_ENABLED} | PAPER_SESSION_AUTHORIZED={s.PAPER_SESSION_AUTHORIZED}\n"
            f"Session ({today_ist}): {sess.status if sess else 'NOT_AUTHORIZED'} | Expires: {exp_str}\n"
            f"Windows: Entry {s.PAPER_ENTRY_START_IST}–14:45 IST | Square-off 15:15 IST\n"
            f"Open Positions: {open_cnt} | Unresolved Exposure: {unres_cnt}\n"
            f"Account: {acc.account_uid if acc else 'NOT_INITIALIZED'}"
        )
    elif resolved_cmd == "/paper_account":
        from app.models.paper_trading import PaperAccount

        acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == "PAPER_DEFAULT")).scalar_one_or_none()
        if acc is None:
            reply = "Paper account PAPER_DEFAULT not initialized."
        else:
            net_r = acc.realized_pnl - acc.total_charges_inr
            reply = (
                f"Paper Portfolio: {acc.account_uid} (PAPER TRADE — SIMULATED EXECUTION ONLY)\n"
                f"Initial Capital: {acc.initial_capital} | Available Cash: {acc.available_cash}\n"
                f"Total Equity: {acc.total_equity} | Cost Basis: {acc.position_cost_basis}\n"
                f"Gross Realized: {acc.realized_pnl} | Charges: {acc.total_charges_inr} | Net Realized: {net_r}\n"
                f"Unrealized P&L: {acc.unrealized_pnl} | Drawdown: {acc.current_drawdown_pct}"
            )
    elif resolved_cmd == "/pnl":
        from app.models.paper_trading import PaperAccount, PaperTrade

        acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == "PAPER_DEFAULT")).scalar_one_or_none()
        if acc is None:
            reply = "Paper account PAPER_DEFAULT not initialized."
        else:
            today_ist = datetime.now(timezone.utc).astimezone(IST).date()
            today_trades = db.execute(select(func.count(PaperTrade.id)).where(PaperTrade.account_id == acc.id, PaperTrade.session_date_ist == today_ist)).scalar() or 0
            net_r = acc.realized_pnl - acc.total_charges_inr
            reply = (
                f"Paper P&L ({today_ist}) — SIMULATED EXECUTION ONLY\n"
                f"Daily P&L: {acc.daily_realized_pnl} | Weekly P&L: {acc.weekly_realized_pnl}\n"
                f"Cumulative Gross: {acc.realized_pnl} | Charges: {acc.total_charges_inr} | Net: {net_r}\n"
                f"Unrealized: {acc.unrealized_pnl} | Drawdown: {acc.current_drawdown_pct}\n"
                f"Completed Trades Today: {today_trades}"
            )
    elif resolved_cmd == "/risk":
        from app.models.paper_trading import PaperAccount, PaperPosition
        from app.models.risk import RiskCapitalAccount, RiskKillSwitchState

        acc = db.execute(select(PaperAccount).where(PaperAccount.account_uid == "PAPER_DEFAULT")).scalar_one_or_none()
        ks = db.execute(select(RiskKillSwitchState).where(RiskKillSwitchState.account_uid == (acc.risk_account_uid if acc else "PAPER_DEFAULT"))).scalar_one_or_none()
        risk_acc = db.execute(select(RiskCapitalAccount).where(RiskCapitalAccount.account_uid == (acc.risk_account_uid if acc else "PAPER_DEFAULT"))).scalar_one_or_none()
        unres = db.execute(select(func.count(PaperPosition.id)).where(PaperPosition.status == "UNRESOLVED_EXIT")).scalar() or 0
        reply = (
            f"Paper Risk Status — SIMULATED EXECUTION ONLY\n"
            f"Kill Switch: {'HALTED (' + str(ks.reason) + ')' if (ks and ks.is_halted) else 'ACTIVE (NOT HALTED)'}\n"
            f"Daily P&L: {acc.daily_realized_pnl if acc else 'N/A'} | Weekly P&L: {acc.weekly_realized_pnl if acc else 'N/A'}\n"
            f"Drawdown: {acc.current_drawdown_pct if acc else 'N/A'}\n"
            f"Consecutive Losses: {risk_acc.consecutive_losses if risk_acc else 0}\n"
            f"Unresolved Exposure Count: {unres}"
        )
    elif resolved_cmd == "/paper_positions":
        from app.models.paper_trading import PaperPosition

        rows = list(db.execute(select(PaperPosition).where(PaperPosition.status.in_(("OPEN", "PENDING_EXIT", "UNRESOLVED_EXIT"))).order_by(PaperPosition.id.desc()).limit(5)).scalars().all())
        if not rows:
            reply = "No open/pending/unresolved paper positions."
        else:
            lines = ["Active Paper Positions (PAPER TRADE — SIMULATED EXECUTION ONLY):"]
            for p in rows:
                lines.append(f"- {p.contract_symbol} | {p.status} | qty={p.open_qty} | entry={p.avg_entry_price} | mark={p.last_mark_price} | SL={p.stop_loss_price} | T={p.target_price}")
            reply = "\n".join(lines)
    elif resolved_cmd == "/paper_trades":
        from app.models.paper_trading import PaperTrade

        rows = list(db.execute(select(PaperTrade).order_by(PaperTrade.id.desc()).limit(5)).scalars().all())
        if not rows:
            reply = "No completed paper trades recorded (0 trades)."
        else:
            lines = ["Latest Completed Paper Trades (PAPER TRADE — SIMULATED EXECUTION ONLY):"]
            for t in rows:
                lines.append(f"- {t.session_date_ist} | {t.contract_symbol} | {t.exit_reason} | net={t.net_pnl_inr}")
            reply = "\n".join(lines)
    elif resolved_cmd == "/paper_summary":
        from app.models.paper_trading import PaperDailySummary

        d = db.execute(select(PaperDailySummary).order_by(PaperDailySummary.session_date_ist.desc()).limit(1)).scalar_one_or_none()
        if d is None:
            reply = "No durable paper daily summaries recorded."
        else:
            wr = f"{round(d.winning_trades / d.trades_count * 100, 1)}%" if d.trades_count > 0 else "Unavailable (0 trades)"
            zero_tag = " [ZERO-TRADE SESSION]" if d.trades_count == 0 else ""
            reply = (
                f"Daily Paper Summary ({d.session_date_ist}){zero_tag}\n"
                f"Equity: {d.closing_equity_inr} (Open: {d.opening_equity_inr})\n"
                f"Trades: {d.trades_count} | Win Rate: {wr}\n"
                f"Realized Net: {d.realized_pnl_inr} | Charges: {d.total_charges_inr}"
            )
    elif resolved_cmd == "/paper_recon":
        from app.models.paper_trading import PaperReconciliationReport

        r = db.execute(select(PaperReconciliationReport).order_by(PaperReconciliationReport.id.desc()).limit(1)).scalar_one_or_none()
        if r is None:
            reply = "No paper reconciliation reports recorded."
        else:
            reply = f"Latest Paper Reconciliation ({r.session_date_ist}): {r.status} | Resolved={r.resolved} | Report={r.report_uid}"
    else:
        return {
            "authorized": True,
            "command": cmd,
            "reply": (
                "Read-only commands: "
                "/status, /model, /market, /signals, /health, /errors, /report, /uptime, "
                "/portfolio, /positions, /trades, /pnl, /risk, /session, /reconciliation, /help, "
                "/paper_status, /paper_account, /paper_positions, /paper_trades, /paper_summary, /paper_recon"
            ),
        }

    safe_reply = redact_secrets(reply, s)
    if len(safe_reply) > 3900:
        safe_reply = safe_reply[:3885] + "\n...(truncated)"
    return {"authorized": True, "command": cmd, "reply": safe_reply}
