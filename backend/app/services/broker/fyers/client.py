import httpx
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.market_data.providers.fyers.client import FyersProvider
from app.services.broker.fyers.configuration import assert_read_only_endpoint
from app.services.broker.fyers.token_manager import get_active_access_token


class ReadOnlyFyersProvider(FyersProvider):
    """FyersProvider bound to the active authenticated session and strict read-only allowlist."""

    def _request_json(self, method: str, url: str, params=None):
        assert_read_only_endpoint(method, url)
        return super()._request_json(method, url, params=params)


def get_fyers_client(
    db: Session | None = None,
    http_client: httpx.Client | None = None,
    settings: Settings | None = None,
) -> ReadOnlyFyersProvider:
    s = settings or get_settings()
    if db is not None:
        token = get_active_access_token(db, settings=s)
        effective = s.model_copy(update={"FYERS_ACCESS_TOKEN": token or ""})
        return ReadOnlyFyersProvider(effective, http_client=http_client)
    return ReadOnlyFyersProvider(s, http_client=http_client)
