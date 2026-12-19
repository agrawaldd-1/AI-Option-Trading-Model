from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any


class NewsProvider(ABC):
    """Provider-independent contract for financial news ingestion."""

    @abstractmethod
    def fetch_latest(self) -> list[dict[str, Any]]:
        """Fetch latest available news items."""

    @abstractmethod
    def fetch_historical(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        """Fetch historical news items if supported and licensed."""

    @abstractmethod
    def get_provider_status(self) -> dict[str, Any]:
        """Return explicit provider availability, entitlement, and historical coverage status."""
