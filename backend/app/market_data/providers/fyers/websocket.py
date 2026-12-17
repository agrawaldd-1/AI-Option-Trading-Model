from typing import Any

from app.core.config import Settings


class FyersWebSocketManager:
    """Reports FYERS WebSocket readiness without running a live trading loop in Phase 2."""

    def __init__(self, settings: Settings) -> None:
        self._enabled = settings.FYERS_WEBSOCKET_ENABLED
        self._configured = bool(
            settings.FYERS_CLIENT_ID.strip() and settings.FYERS_ACCESS_TOKEN.strip()
        )

    def status(self) -> dict[str, Any]:
        if not self._enabled:
            return {
                "provider": "fyers",
                "enabled": False,
                "connected": False,
                "reason": "FYERS_WEBSOCKET_ENABLED is false in configuration.",
            }
        if not self._configured:
            return {
                "provider": "fyers",
                "enabled": True,
                "connected": False,
                "reason": "FYERS credentials not configured for WebSocket handshake.",
            }
        return {
            "provider": "fyers",
            "enabled": True,
            "connected": False,
            "reason": "WebSocket handshake ready for explicit connectivity test (no background trading loop in Phase 2).",
        }
