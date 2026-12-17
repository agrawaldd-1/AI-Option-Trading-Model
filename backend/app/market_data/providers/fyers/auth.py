from app.core.config import Settings
from app.market_data.providers.base import ProviderAuthError


class FyersAuthManager:
    """Builds FYERS V3 authorization headers without exposing secrets in logs."""

    def __init__(self, settings: Settings) -> None:
        self._client_id = settings.FYERS_CLIENT_ID.strip()
        self._access_token = settings.FYERS_ACCESS_TOKEN.strip()

    def is_configured(self) -> bool:
        return bool(self._client_id and self._access_token)

    def get_auth_header(self) -> str:
        """Return FYERS V3 Authorization header (`client_id:access_token`)."""
        if not self._client_id or not self._access_token:
            raise ProviderAuthError(
                "FYERS credentials not configured. Set FYERS_CLIENT_ID and FYERS_ACCESS_TOKEN in .env."
            )
        return f"{self._client_id}:{self._access_token}"
