import time
from datetime import date, datetime, timezone
from typing import Any

import httpx

from app.core.config import Settings
from app.core.logging import get_logger
from app.market_data.providers.base import (
    MarketDataProvider,
    ProviderAuthError,
    ProviderConnectionError,
    ProviderDataError,
    ProviderFetchResult,
    ProviderRateLimitError,
)
from app.market_data.providers.fyers.auth import FyersAuthManager
from app.market_data.providers.fyers.expired_contracts import (
    parse_expired_contracts_response,
    parse_expiry_dates_response,
)
from app.market_data.providers.fyers.historical import (
    TIMEFRAME_MAP,
    parse_historical_candles_response,
)
from app.market_data.providers.fyers.quotes import (
    parse_market_depth_response,
    parse_option_chain_response,
    parse_quotes_response,
)
from app.market_data.providers.fyers.websocket import FyersWebSocketManager
from app.market_data.schemas.candle import SupportedTimeframe
from app.market_data.schemas.instrument import NormalizedInstrument

logger = get_logger(__name__)


class FyersProvider(MarketDataProvider):
    """FYERS API V3 MarketDataProvider implementation."""

    name = "fyers"

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._settings = settings
        self._auth = FyersAuthManager(settings)
        self._api_base = settings.FYERS_API_BASE_URL.rstrip("/")
        self._data_base = settings.FYERS_DATA_API_BASE_URL.rstrip("/")
        self._timeout = settings.MARKET_DATA_REQUEST_TIMEOUT
        self._max_retries = settings.MARKET_DATA_MAX_RETRIES
        self._ws = FyersWebSocketManager(settings)
        self._client = http_client or httpx.Client(timeout=self._timeout)

    def is_configured(self) -> bool:
        return self._auth.is_configured()

    def _request_json(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], datetime, datetime]:
        """Execute HTTP request with bounded retries and exponential backoff on transient errors."""
        headers = {"Authorization": self._auth.get_auth_header()}
        last_exc: Exception | None = None

        for attempt in range(self._max_retries + 1):
            req_ts = datetime.now(timezone.utc)
            try:
                response = self._client.request(
                    method=method,
                    url=url,
                    params=params,
                    headers=headers,
                    timeout=self._timeout,
                )
            except httpx.RequestError as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    time.sleep(min(2**attempt, 8))
                    continue
                raise ProviderConnectionError(
                    f"FYERS network error on {url}: {exc.__class__.__name__}"
                ) from exc

            recv_ts = datetime.now(timezone.utc)

            if response.status_code in (401, 403):
                raise ProviderAuthError("FYERS authentication failed or token expired.")

            if response.status_code == 429:
                if attempt < self._max_retries:
                    time.sleep(min(2**attempt, 8))
                    continue
                raise ProviderRateLimitError("FYERS API rate limit exceeded.")

            if response.status_code >= 500:
                last_exc = ProviderConnectionError(
                    f"FYERS upstream server error ({response.status_code})."
                )
                if attempt < self._max_retries:
                    time.sleep(min(2**attempt, 8))
                    continue
                raise last_exc

            if response.status_code >= 400:
                raise ProviderDataError(
                    f"FYERS client error ({response.status_code}) for {url}."
                )

            try:
                payload = response.json()
            except ValueError as exc:
                raise ProviderDataError("FYERS returned invalid JSON payload.") from exc

            if not isinstance(payload, dict):
                raise ProviderDataError("FYERS response payload must be a JSON object.")

            # FYERS uses s='error' or negative code for API-level errors
            if payload.get("s") == "error":
                code = payload.get("code")
                msg = str(payload.get("message", "Unknown FYERS error"))
                if code in (-15, -16, -17, -8):
                    raise ProviderAuthError(f"FYERS auth error (code={code}): {msg}")
                if code in (-429, 429):
                    raise ProviderRateLimitError(f"FYERS rate limit (code={code}): {msg}")
                raise ProviderDataError(f"FYERS API error (code={code}): {msg}")

            return payload, req_ts, recv_ts

        raise ProviderConnectionError(f"FYERS request failed after retries: {last_exc}")

    def validate_auth(self) -> dict[str, Any]:
        endpoint = f"{self._api_base}/profile"
        payload, _, recv_ts = self._request_json("GET", endpoint)
        data = payload.get("data", {})
        return {
            "provider": self.name,
            "authenticated": True,
            "account_name": data.get("name"),
            "fy_id": data.get("fy_id"),
            "checked_at": recv_ts.isoformat(),
        }

    def get_historical_candles(
        self,
        symbol: str,
        timeframe: SupportedTimeframe,
        start_date: date,
        end_date: date,
        include_oi: bool = False,
    ) -> ProviderFetchResult:
        if timeframe not in TIMEFRAME_MAP:
            raise ProviderDataError(f"Unsupported timeframe: {timeframe}")

        endpoint = f"{self._data_base}/history"
        params = {
            "symbol": symbol,
            "resolution": TIMEFRAME_MAP[timeframe],
            "date_format": "1",
            "range_from": start_date.isoformat(),
            "range_to": end_date.isoformat(),
            "cont_flag": "1",
            "oi_flag": "1" if include_oi else "0",
        }
        payload, req_ts, recv_ts = self._request_json("GET", endpoint, params=params)
        candles = parse_historical_candles_response(
            payload=payload,
            provider=self.name,
            symbol=symbol,
            timeframe=timeframe,
        )
        return ProviderFetchResult(
            items=candles,
            raw_payload=payload,
            endpoint=endpoint,
            request_parameters=params,
            request_timestamp=req_ts,
            received_timestamp=recv_ts,
        )

    def get_expiry_dates(self, underlying: str = "NIFTY") -> ProviderFetchResult:
        endpoint = f"{self._data_base}/expired-options/expiries"
        params = {"symbol": underlying, "exchange": "NSE"}
        payload, req_ts, recv_ts = self._request_json("GET", endpoint, params=params)
        expiries = parse_expiry_dates_response(payload)
        return ProviderFetchResult(
            items=expiries,
            raw_payload=payload,
            endpoint=endpoint,
            request_parameters=params,
            request_timestamp=req_ts,
            received_timestamp=recv_ts,
        )

    def get_expired_contracts(
        self,
        underlying: str,
        expiry_date: date,
    ) -> ProviderFetchResult:
        endpoint = f"{self._data_base}/expired-options/contracts"
        params = {
            "symbol": underlying,
            "exchange": "NSE",
            "expiry": expiry_date.isoformat(),
        }
        payload, req_ts, recv_ts = self._request_json("GET", endpoint, params=params)
        contracts = parse_expired_contracts_response(
            payload=payload,
            provider=self.name,
            underlying=underlying,
            expiry_date=expiry_date,
        )
        return ProviderFetchResult(
            items=contracts,
            raw_payload=payload,
            endpoint=endpoint,
            request_parameters=params,
            request_timestamp=req_ts,
            received_timestamp=recv_ts,
        )

    def get_expired_historical_candles(
        self,
        instrument: NormalizedInstrument,
        timeframe: SupportedTimeframe,
        start_date: date,
        end_date: date,
        include_oi: bool = True,
        include_greeks: bool = True,
    ) -> ProviderFetchResult:
        if timeframe not in TIMEFRAME_MAP:
            raise ProviderDataError(f"Unsupported timeframe: {timeframe}")

        endpoint = f"{self._data_base}/expired-options/history"
        params = {
            "symbol": instrument.symbol,
            "resolution": TIMEFRAME_MAP[timeframe],
            "date_format": "1",
            "range_from": start_date.isoformat(),
            "range_to": end_date.isoformat(),
            "oi_flag": "1" if include_oi else "0",
            "greeks_flag": "1" if include_greeks else "0",
        }
        payload, req_ts, recv_ts = self._request_json("GET", endpoint, params=params)
        candles = parse_historical_candles_response(
            payload=payload,
            provider=self.name,
            symbol=instrument.symbol,
            timeframe=timeframe,
        )
        return ProviderFetchResult(
            items=candles,
            raw_payload=payload,
            endpoint=endpoint,
            request_parameters=params,
            request_timestamp=req_ts,
            received_timestamp=recv_ts,
        )

    def get_quotes(self, symbols: list[str]) -> ProviderFetchResult:
        endpoint = f"{self._data_base}/quotes"
        params = {"symbols": ",".join(symbols)}
        payload, req_ts, recv_ts = self._request_json("GET", endpoint, params=params)
        quotes = parse_quotes_response(payload=payload, provider=self.name)
        return ProviderFetchResult(
            items=quotes,
            raw_payload=payload,
            endpoint=endpoint,
            request_parameters=params,
            request_timestamp=req_ts,
            received_timestamp=recv_ts,
        )

    def get_market_depth(self, symbol: str) -> ProviderFetchResult:
        endpoint = f"{self._data_base}/depth"
        params = {"symbol": symbol, "ohlcv_flag": "1"}
        payload, req_ts, recv_ts = self._request_json("GET", endpoint, params=params)
        quote = parse_market_depth_response(
            payload=payload,
            provider=self.name,
            symbol=symbol,
        )
        return ProviderFetchResult(
            items=[quote] if quote else [],
            raw_payload=payload,
            endpoint=endpoint,
            request_parameters=params,
            request_timestamp=req_ts,
            received_timestamp=recv_ts,
        )

    def get_option_chain(
        self,
        underlying: str = "NIFTY",
        strike_count: int = 10,
    ) -> ProviderFetchResult:
        endpoint = f"{self._data_base}/options-chain-v3"
        params = {"symbol": underlying, "strikecount": strike_count}
        payload, req_ts, recv_ts = self._request_json("GET", endpoint, params=params)
        items = parse_option_chain_response(payload=payload, provider=self.name)
        return ProviderFetchResult(
            items=items,
            raw_payload=payload,
            endpoint=endpoint,
            request_parameters=params,
            request_timestamp=req_ts,
            received_timestamp=recv_ts,
        )

    def check_websocket_status(self) -> dict[str, Any]:
        return self._ws.status()
