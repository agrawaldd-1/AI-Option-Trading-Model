import asyncio
import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import websockets

from app.core.config import Settings
from app.core.logging import get_logger
from app.market_data.providers.base import ProviderAuthError, ProviderConnectionError

logger = get_logger(__name__)

FYERS_WS_DATA_URL = "wss://rtsocket-api.fyers.in/versova"


class FyersWebSocketManager:
    """Async FYERS V3 WebSocket client for connectivity, subscription, and tick normalization."""

    def __init__(self, settings: Settings, ws_url: str = FYERS_WS_DATA_URL) -> None:
        self._enabled = settings.FYERS_WEBSOCKET_ENABLED
        self._client_id = settings.FYERS_CLIENT_ID.strip()
        self._access_token = settings.FYERS_ACCESS_TOKEN.strip()
        self._ws_url = ws_url
        self._connection: Any = None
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
        return {
            "provider": "fyers",
            "enabled": True,
            "connected": self._connection is not None,
            "subscribed_symbols": sorted(self._subscribed_symbols),
            "reason": "Connected" if self._connection is not None else "Ready to connect.",
        }

    async def connect(self) -> None:
        if not self._enabled:
            raise ProviderConnectionError("FYERS WebSocket is disabled in configuration.")
        if not self.is_configured:
            raise ProviderAuthError("FYERS credentials missing for WebSocket connection.")

        headers = {"Authorization": f"{self._client_id}:{self._access_token}"}
        try:
            self._connection = await websockets.connect(
                self._ws_url,
                additional_headers=headers,
                open_timeout=10,
            )
            logger.info("Connected to FYERS WebSocket.")
        except Exception as exc:
            self._connection = None
            raise ProviderConnectionError(
                f"Failed to connect to FYERS WebSocket: {exc.__class__.__name__}"
            ) from exc

    async def subscribe(self, symbols: list[str]) -> None:
        if self._connection is None:
            raise ProviderConnectionError("WebSocket is not connected.")
        payload = {"T": "SUB_L2", "L2LIST": symbols, "SUB_T": 1}
        await self._connection.send(json.dumps(payload))
        self._subscribed_symbols.update(symbols)

    async def unsubscribe(self, symbols: list[str]) -> None:
        if self._connection is None:
            return
        payload = {"T": "SUB_L2", "L2LIST": symbols, "SUB_T": 0}
        await self._connection.send(json.dumps(payload))
        self._subscribed_symbols.difference_update(symbols)

    @staticmethod
    def normalize_tick(raw_message: str | bytes) -> dict[str, Any]:
        """Normalize incoming JSON tick payload into canonical dict."""
        data = json.loads(raw_message)
        return {
            "provider": "fyers",
            "symbol": data.get("symbol") or data.get("n"),
            "ltp": str(Decimal(str(data["ltp"]))) if data.get("ltp") is not None else None,
            "volume": int(data["vol_traded_today"]) if data.get("vol_traded_today") is not None else None,
            "oi": int(data["oi"]) if data.get("oi") is not None else None,
            "received_at": datetime.now(timezone.utc).isoformat(),
            "raw": data,
        }

    async def receive_sample_ticks(
        self, count: int = 1, timeout_seconds: float = 5.0
    ) -> list[dict[str, Any]]:
        if self._connection is None:
            raise ProviderConnectionError("WebSocket is not connected.")
        ticks: list[dict[str, Any]] = []
        for _ in range(count):
            msg = await asyncio.wait_for(self._connection.recv(), timeout=timeout_seconds)
            ticks.append(self.normalize_tick(msg))
        return ticks

    async def close(self) -> None:
        if self._connection is not None:
            await self._connection.close()
            self._connection = None
            self._subscribed_symbols.clear()
