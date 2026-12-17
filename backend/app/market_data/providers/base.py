from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from app.market_data.schemas.candle import NormalizedCandle, SupportedTimeframe
from app.market_data.schemas.instrument import NormalizedInstrument
from app.market_data.schemas.market_quote import NormalizedQuote


class ProviderError(Exception):
    """Base exception for market data provider errors."""


class ProviderAuthError(ProviderError):
    """Raised when provider credentials or access token are missing/invalid/expired."""


class ProviderRateLimitError(ProviderError):
    """Raised when provider API rate limit is exceeded."""


class ProviderConnectionError(ProviderError):
    """Raised on network or upstream connectivity failure."""


class ProviderDataError(ProviderError):
    """Raised when provider returns malformed or unexpected data."""


@dataclass
class ProviderFetchResult:
    """Wrapper returning normalized items alongside raw provider metadata for auditability."""

    items: list[Any] = field(default_factory=list)
    raw_payload: dict[str, Any] | list[Any] = field(default_factory=dict)
    endpoint: str = ""
    request_parameters: dict[str, Any] = field(default_factory=dict)
    request_timestamp: datetime | None = None
    received_timestamp: datetime | None = None


class MarketDataProvider(ABC):
    """Provider-independent interface for historical and live market data."""

    name: str

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if minimum required credentials are present (never validates remotely)."""

    @abstractmethod
    def validate_auth(self) -> dict[str, Any]:
        """Validate authentication against provider profile/token endpoint."""

    @abstractmethod
    def get_historical_candles(
        self,
        symbol: str,
        timeframe: SupportedTimeframe,
        start_date: date,
        end_date: date,
        include_oi: bool = False,
    ) -> ProviderFetchResult:
        """Fetch historical OHLCV candles for an index, equity, or active contract."""

    @abstractmethod
    def get_expiry_dates(self, underlying: str = "NIFTY") -> ProviderFetchResult:
        """Discover available expired/historical expiry dates for an underlying."""

    @abstractmethod
    def get_expired_contracts(
        self,
        underlying: str,
        expiry_date: date,
    ) -> ProviderFetchResult:
        """Discover exact expired CE/PE contracts for a given underlying and expiry."""

    @abstractmethod
    def get_expired_historical_candles(
        self,
        instrument: NormalizedInstrument,
        timeframe: SupportedTimeframe,
        start_date: date,
        end_date: date,
        include_oi: bool = True,
        include_greeks: bool = True,
    ) -> ProviderFetchResult:
        """Fetch historical candles for an expired option contract."""

    @abstractmethod
    def get_quotes(self, symbols: list[str]) -> ProviderFetchResult:
        """Fetch current quotes for one or more symbols."""

    @abstractmethod
    def get_market_depth(self, symbol: str) -> ProviderFetchResult:
        """Fetch current bid/ask market depth for a symbol, if supported."""

    @abstractmethod
    def get_option_chain(
        self,
        underlying: str = "NIFTY",
        strike_count: int = 10,
    ) -> ProviderFetchResult:
        """Fetch current live option-chain snapshot."""

    @abstractmethod
    def check_websocket_status(self) -> dict[str, Any]:
        """Check WebSocket readiness/configuration without starting a live trading loop."""
