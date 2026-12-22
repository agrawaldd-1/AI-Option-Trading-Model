from collections import deque
from typing import Any

from app.core.config import get_settings
from app.market_data.providers.fyers.websocket import FyersWebSocketManager
from app.services.broker.fyers.configuration import get_fyers_plan_limits


class ReadOnlyFyersWSClient:
    """
    Market-data-only FYERS WebSocket wrapper with bounded queue and exponential backoff.
    Never connects to order-execution WebSockets.
    """

    def __init__(self, max_queue_size: int = 2000) -> None:
        self._settings = get_settings()
        self._limits = get_fyers_plan_limits(self._settings)
        self._ws = FyersWebSocketManager(self._settings)
        self._queue: deque[dict[str, Any]] = deque(maxlen=max_queue_size)
        self._backoff_sec = 1.0

    def validate_subscription_budget(self, symbols: list[str]) -> list[str]:
        if len(symbols) > self._limits.ws_max_symbols:
            raise ValueError(f"Subscription count {len(symbols)} exceeds plan limit {self._limits.ws_max_symbols}")
        return symbols

    def next_reconnect_delay(self) -> float:
        d = self._backoff_sec
        self._backoff_sec = min(self._backoff_sec * 2.0, 60.0)
        return d

    def reset_backoff(self) -> None:
        self._backoff_sec = 1.0

    def enqueue_tick(self, raw_tick: dict[str, Any]) -> None:
        self._queue.append(raw_tick)
