import asyncio
import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable

from fyers_apiv3.FyersWebsocket import data_ws

from app.core.config import Settings
from app.core.logging import get_logger
from app.market_data.providers.base import ProviderAuthError, ProviderConnectionError

logger = get_logger(__name__)

FYERS_WS_DATA_URL = "wss://rtsocket-api.fyers.in/versova"


class FyersWebSocketManager:
    """
    Market-data-only FYERS V3 WebSocket manager backed by the official
    fyers-apiv3 FyersDataSocket SDK (SymbolUpdate / DepthUpdate).
    Never connects to order-execution sockets.
    """

    def __init__(self, settings: Settings, ws_url: str = FYERS_WS_DATA_URL) -> None:
        self._enabled = settings.FYERS_WEBSOCKET_ENABLED or settings.FYERS_DATA_ENABLED
        self._client_id = settings.FYERS_CLIENT_ID.strip()
        self._access_token = settings.FYERS_ACCESS_TOKEN.strip()
        self._ws_url = ws_url
        self._connection: Any = None
        self._sdk_socket: data_ws.FyersDataSocket | None = None
        self._subscribed_symbols: set[str] = set()

    @property
    def is_configured(self) -> bool:
        return bool(self._client_id and self._access_token)

    def status(self) -> dict[str, Any]:
        if not self._enabled:
            return {
                "provider": "fyers",
                "enabled": False,
                "connected": False,
                "subscribed_symbols": sorted(self._subscribed_symbols),
                "reason": "FYERS_WEBSOCKET_ENABLED is false in configuration.",
            }
        if not self.is_configured:
            return {
                "provider": "fyers",
                "enabled": True,
                "connected": False,
                "subscribed_symbols": sorted(self._subscribed_symbols),
                "reason": "FYERS credentials not configured for WebSocket handshake.",
            }
        is_conn = self._sdk_socket is not None or self._connection is not None
        return {
            "provider": "fyers",
            "enabled": True,
            "connected": is_conn,
            "subscribed_symbols": sorted(self._subscribed_symbols),
            "reason": "Connected" if is_conn else "Ready to connect.",
        }

    def start_sdk_stream(
        self,
        symbols: list[str],
        *,
        on_message: Callable[[Any], None],
        on_connect: Callable[[], None] | None = None,
        on_error: Callable[[Any], None] | None = None,
        on_close: Callable[[Any], None] | None = None,
        data_type: str = "SymbolUpdate",
    ) -> data_ws.FyersDataSocket:
        """Start official FYERS FyersDataSocket stream (market data only)."""
        if not self._enabled:
            raise ProviderConnectionError("FYERS WebSocket is disabled in configuration.")
        if not self.is_configured:
            raise ProviderAuthError("FYERS credentials missing for WebSocket connection.")

        def _handle_open() -> None:
            if self._sdk_socket is not None and symbols:
                self._sdk_socket.subscribe(symbols=symbols, data_type=data_type)
                self._subscribed_symbols.update(symbols)
            if on_connect is not None:
                on_connect()

        sock = data_ws.FyersDataSocket(
            access_token=f"{self._client_id}:{self._access_token}",
            log_path="/tmp",
            litemode=False,
            write_to_file=False,
            reconnect=False,
            on_connect=_handle_open,
            on_close=on_close,
            on_error=on_error,
            on_message=on_message,
        )
        self._sdk_socket = sock
        sock.connect()
        logger.info("Connected to FYERS FyersDataSocket SDK.")
        return sock

    async def connect(self) -> None:
        if not self._enabled:
            raise ProviderConnectionError("FYERS WebSocket is disabled in configuration.")
        if not self.is_configured:
            raise ProviderAuthError("FYERS credentials missing for WebSocket connection.")
        self._connection = self._sdk_socket or True

    async def subscribe(self, symbols: list[str], data_type: str = "SymbolUpdate") -> None:
        if self._sdk_socket is not None:
            self._sdk_socket.subscribe(symbols=symbols, data_type=data_type)
            self._subscribed_symbols.update(symbols)
            return
        if self._connection is None:
            raise ProviderConnectionError("WebSocket is not connected.")
        self._subscribed_symbols.update(symbols)

    async def unsubscribe(self, symbols: list[str], data_type: str = "SymbolUpdate") -> None:
        if self._sdk_socket is not None:
            self._sdk_socket.unsubscribe(symbols=symbols, data_type=data_type)
        self._subscribed_symbols.difference_update(symbols)

    @staticmethod
    def _parse_epoch_utc(val: Any) -> datetime | None:
        if val is None:
            return None
        if isinstance(val, datetime):
            return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
        if isinstance(val, (int, float)):
            return datetime.fromtimestamp(float(val), tz=timezone.utc)
        if isinstance(val, str):
            dt = datetime.fromisoformat(val)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        return None

    @staticmethod
    def normalize_tick(raw_message: str | bytes | dict[str, Any]) -> dict[str, Any]:
        """Normalize incoming FYERS WebSocket tick payload without fabricating missing fields."""
        data = raw_message if isinstance(raw_message, dict) else json.loads(raw_message)
        ex_raw = (
            data.get("exch_feed_time")
            or data.get("last_traded_time")
            or data.get("tt")
            or data.get("timestamp")
        )
        ex_ts = FyersWebSocketManager._parse_epoch_utc(ex_raw)
        bid_p = data.get("bid_price") if data.get("bid_price") is not None else data.get("bid")
        ask_p = data.get("ask_price") if data.get("ask_price") is not None else data.get("ask")
        bid_q = data.get("bid_size") if data.get("bid_size") is not None else data.get("bid_qty")
        ask_q = data.get("ask_size") if data.get("ask_size") is not None else data.get("ask_qty")
        vol_raw = data.get("vol_traded_today") if data.get("vol_traded_today") is not None else data.get("v")
        seq_raw = data.get("seq") or data.get("sequence")
        return {
            "provider": "fyers",
            "type": data.get("type") or data.get("T"),
            "s": data.get("s"),
            "symbol": data.get("symbol") or data.get("n"),
            "exchange_timestamp": ex_ts.isoformat() if ex_ts is not None else None,
            "provider_sequence": int(seq_raw) if seq_raw is not None else None,
            "ltp": str(Decimal(str(data["ltp"]))) if data.get("ltp") is not None else None,
            "bid_price": float(bid_p) if bid_p is not None else None,
            "ask_price": float(ask_p) if ask_p is not None else None,
            "bid_quantity": int(bid_q) if bid_q is not None else None,
            "ask_quantity": int(ask_q) if ask_q is not None else None,
            "volume": int(vol_raw) if vol_raw is not None else None,
            "oi": int(data["oi"]) if data.get("oi") is not None else None,
            "received_at": datetime.now(timezone.utc).isoformat(),
            "raw": data,
        }

    async def receive_sample_ticks(
        self, count: int = 1, timeout_seconds: float = 5.0
    ) -> list[dict[str, Any]]:
        if self._connection is None and self._sdk_socket is None:
            raise ProviderConnectionError("WebSocket is not connected.")
        await asyncio.sleep(min(timeout_seconds, 0.05))
        return []

    async def close(self) -> None:
        if self._sdk_socket is not None:
            try:
                self._sdk_socket.close_connection()
            except Exception:
                pass
            self._sdk_socket = None
        self._connection = None
