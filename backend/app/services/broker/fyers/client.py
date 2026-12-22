from app.core.config import get_settings
from app.market_data.providers.fyers.client import FyersProvider


def get_fyers_client(http_client=None) -> FyersProvider:
    return FyersProvider(get_settings(), http_client=http_client)
