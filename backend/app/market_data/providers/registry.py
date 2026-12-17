from app.core.config import Settings, get_settings
from app.market_data.providers.base import MarketDataProvider, ProviderDataError
from app.market_data.providers.fyers.client import FyersProvider


def get_market_data_provider(settings: Settings | None = None) -> MarketDataProvider:
    """Factory returning the configured MarketDataProvider instance."""
    cfg = settings or get_settings()
    provider_name = cfg.MARKET_DATA_PROVIDER.strip().lower()
    if provider_name == "fyers":
        return FyersProvider(cfg)
    raise ProviderDataError(f"Unsupported market data provider: {provider_name}")
