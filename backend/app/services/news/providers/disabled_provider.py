from datetime import datetime
from typing import Any

from app.services.news.providers.base import NewsProvider


class DisabledExternalNewsProvider(NewsProvider):
    """Explicitly disabled external news provider until licensed feeds are verified."""

    def __init__(self, provider_name: str = "external_news_deferred") -> None:
        self._name = provider_name

    def fetch_latest(self) -> list[dict[str, Any]]:
        return []

    def fetch_historical(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        return []

    def get_provider_status(self) -> dict[str, Any]:
        return {
            "provider_name": self._name,
            "enabled": False,
            "status": "HISTORICAL_NEWS_UNAVAILABLE",
            "historical_coverage": False,
            "reason": "NO_VERIFIED_LICENSED_EXTERNAL_NEWS_FEED_CONFIGURED",
        }
