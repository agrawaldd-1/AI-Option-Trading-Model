from collections import deque
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.market_data.providers.fyers.websocket import FyersWebSocketManager
from app.services.broker.fyers.configuration import get_fyers_plan_limits
from app.services.broker.fyers.token_manager import get_active_access_token


class ReadOnlyFyersWSClient:
    """
    Market-data-only FYERS WebSocket wrapper with bounded queue, overflow accounting,
    heartbeat tracking, subscription acknowledgement, and exponential backoff.
    Never connects to order-execution WebSockets.
    """

    def __init__(
        self,
        max_queue_size: int = 2000,
        *,
        db: Session | None = None,
        settings: Settings | None = None,
        ws_manager: FyersWebSocketManager | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._limits = get_fyers_plan_limits(self._settings)
        if db is not None:
            token = get_active_access_token(db, settings=self._settings) or ""
            eff = self._settings.model_copy(
                update={
                    "FYERS_ACCESS_TOKEN": token,
                    "FYERS_WEBSOCKET_ENABLED": self._settings.FYERS_WEBSOCKET_ENABLED or self._settings.FYERS_DATA_ENABLED,
                }
            )
        else:
            eff = self._settings
        self._ws = ws_manager or FyersWebSocketManager(eff)
        self._max_queue_size = max_queue_size
        self._queue: deque[dict[str, Any]] = deque()
        self._backoff_sec = 1.0
        self.overflow_count = 0
        self.connected = False
        self.subscribed_symbols: list[str] = []
        self.acknowledged_symbols: set[str] = set()
        self.last_heartbeat_at: datetime | None = None
        self.reconnect_count = 0

    def validate_subscription_budget(self, symbols: list[str]) -> list[str]:
        unique_syms = list(dict.fromkeys(symbols))
        if len(unique_syms) > self._limits.ws_max_symbols:
            raise ValueError(
                f"Subscription count {len(unique_syms)} exceeds plan limit {self._limits.ws_max_symbols}"
            )
        return unique_syms

    async def connect_and_subscribe(self, symbols: list[str]) -> dict[str, Any]:
        validated = self.validate_subscription_budget(symbols)
        await self._ws.connect()
        self.connected = True
        self.reset_backoff()
        self.last_heartbeat_at = datetime.now(timezone.utc)
        await self._ws.subscribe(validated)
        self.subscribed_symbols = validated
        return {"connected": True, "subscribed": validated}

    async def reconnect_and_resubscribe(self) -> dict[str, Any]:
        self.reconnect_count += 1
        self.connected = False
        await self._ws.close()
        return await self.connect_and_subscribe(self.subscribed_symbols)

    def record_subscription_ack(self, ack_payload: dict[str, Any]) -> bool:
        if ack_payload.get("s") == "ok" or ack_payload.get("type") == "sub_ack":
            syms = ack_payload.get("symbols") or self.subscribed_symbols
            self.acknowledged_symbols.update(str(s) for s in syms)
            self.last_heartbeat_at = datetime.now(timezone.utc)
            return True
        return False

    def record_heartbeat(self, at: datetime | None = None) -> None:
        self.last_heartbeat_at = at or datetime.now(timezone.utc)

    def next_reconnect_delay(self) -> float:
        d = self._backoff_sec
        self._backoff_sec = min(self._backoff_sec * 2.0, 60.0)
        return d

    def reset_backoff(self) -> None:
        self._backoff_sec = 1.0

    def enqueue_tick(self, raw_tick: dict[str, Any]) -> bool:
        if len(self._queue) >= self._max_queue_size:
            self.overflow_count += 1
            return False
        self._queue.append(raw_tick)
        return True

    def decode_and_enqueue(self, raw_message: str | bytes | dict[str, Any]) -> bool:
        """Decode raw FYERS WebSocket payload using FyersWebSocketManager and enqueue it."""
        normalized = FyersWebSocketManager.normalize_tick(raw_message)
        if normalized.get("s") == "ok" or normalized.get("type") == "sub_ack":
            self.record_subscription_ack(normalized)
            return True
        self.record_heartbeat()
        return self.enqueue_tick(normalized)

    def pop_tick(self) -> dict[str, Any] | None:
        if not self._queue:
            return None
        return self._queue.popleft()

    def queue_depth(self) -> int:
        return len(self._queue)

    async def close(self) -> None:
        await self._ws.close()
        self.connected = False
