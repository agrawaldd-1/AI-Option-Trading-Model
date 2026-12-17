from datetime import date
from decimal import Decimal

import httpx
import pytest

from app.core.config import Settings
from app.market_data.providers.base import (
    ProviderAuthError,
    ProviderDataError,
    ProviderRateLimitError,
)
from app.market_data.providers.fyers.client import FyersProvider
from app.market_data.schemas.instrument import NormalizedInstrument


def _settings(token: str = "test_token") -> Settings:
    return Settings(
        FYERS_CLIENT_ID="TESTAPP-100",
        FYERS_ACCESS_TOKEN=token,
        MARKET_DATA_MAX_RETRIES=1,
    )


def test_missing_credentials_raises_auth_error() -> None:
    provider = FyersProvider(_settings(token=""))
    assert provider.is_configured() is False
    with pytest.raises(ProviderAuthError):
        provider.validate_auth()


def test_auth_success_and_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("Authorization") == "TESTAPP-100:good_token":
            return httpx.Response(
                200,
                json={"s": "ok", "data": {"name": "Test User", "fy_id": "FY1234"}},
            )
        return httpx.Response(401, json={"s": "error", "code": -16, "message": "Invalid token"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    ok_provider = FyersProvider(_settings(token="good_token"), http_client=client)
    res = ok_provider.validate_auth()
    assert res["authenticated"] is True
    assert res["fy_id"] == "FY1234"

    bad_provider = FyersProvider(_settings(token="bad_token"), http_client=client)
    with pytest.raises(ProviderAuthError):
        bad_provider.validate_auth()


def test_expired_ce_pe_discovery_and_candles_with_optional_greeks() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/expired-options/expiries"):
            return httpx.Response(200, json={"s": "ok", "expiries": ["2025-11-27", "2025-12-04"]})
        if path.endswith("/expired-options/contracts"):
            return httpx.Response(
                200,
                json={
                    "s": "ok",
                    "contracts": [
                        {
                            "symbol": "NSE:NIFTY25NOV24000CE",
                            "option_type": "CE",
                            "strike_price": 24000,
                            "expiry": "2025-11-27",
                            "lot_size": 75,
                        },
                        {
                            "symbol": "NSE:NIFTY25NOV24000PE",
                            "option_type": "PE",
                            "strike_price": 24000,
                            "expiry": "2025-11-27",
                            "lot_size": 75,
                        },
                    ],
                },
            )
        if path.endswith("/expired-options/history"):
            return httpx.Response(
                200,
                json={
                    "s": "ok",
                    "candles": [
                        [1764215100, 120.5, 125.0, 118.0, 123.25, 1500, 45000, 14.2, 0.52, 0.001, -12.4, 8.1],
                        [1764215400, 123.25, 126.0, 122.0, 124.0, 800, 45200],
                    ],
                },
            )
        return httpx.Response(404, json={"s": "error", "message": "Not found"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = FyersProvider(_settings(), http_client=client)

    expiries = provider.get_expiry_dates("NIFTY")
    assert expiries.items == [date(2025, 11, 27), date(2025, 12, 4)]

    contracts = provider.get_expired_contracts("NIFTY", date(2025, 11, 27))
    assert len(contracts.items) == 2
    ce_inst: NormalizedInstrument = contracts.items[0]
    assert ce_inst.option_type == "CE"
    assert ce_inst.strike_price == Decimal("24000")

    candles = provider.get_expired_historical_candles(
        instrument=ce_inst,
        timeframe="5m",
        start_date=date(2025, 11, 27),
        end_date=date(2025, 11, 27),
    )
    assert len(candles.items) == 2
    assert candles.items[0].open_interest == 45000
    assert candles.items[0].delta == Decimal("0.52")
    assert candles.items[1].implied_volatility is None  # Null Greeks preserved, not fabricated


def test_quotes_and_market_depth_parsing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/quotes"):
            return httpx.Response(
                200,
                json={
                    "s": "ok",
                    "d": [
                        {
                            "n": "NSE:NIFTY50-INDEX",
                            "v": {"lp": 24150.5, "volume": 0, "bid": 24150.0, "ask": 24151.0},
                        }
                    ],
                },
            )
        if request.url.path.endswith("/depth"):
            return httpx.Response(
                200,
                json={
                    "s": "ok",
                    "d": {
                        "NSE:NIFTY25DEC24000CE": {
                            "ltp": 145.5,
                            "bids": [{"price": 145.0, "volume": 150, "ord": 2}],
                            "ask": [{"price": 145.75, "volume": 75, "ord": 1}],
                        }
                    },
                },
            )
        return httpx.Response(200, json={"s": "no_data", "candles": []})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = FyersProvider(_settings(), http_client=client)

    q_res = provider.get_quotes(["NSE:NIFTY50-INDEX"])
    assert q_res.items[0].ltp == Decimal("24150.5")

    d_res = provider.get_market_depth("NSE:NIFTY25DEC24000CE")
    assert d_res.items[0].best_bid == Decimal("145.0")
    assert d_res.items[0].best_ask == Decimal("145.75")


def test_rate_limit_retries_then_raises_and_malformed_json() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if request.url.path.endswith("/profile"):
            return httpx.Response(429, json={"s": "error", "message": "Rate limit"})
        return httpx.Response(200, text="not-json")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = FyersProvider(_settings(), http_client=client)

    with pytest.raises(ProviderRateLimitError):
        provider.validate_auth()
    assert calls["count"] == 2  # initial + 1 retry

    with pytest.raises(ProviderDataError):
        provider.get_historical_candles("NSE:NIFTY50-INDEX", "5m", date(2025, 1, 1), date(2025, 1, 2))


def test_websocket_tick_normalization() -> None:
    from app.market_data.providers.fyers.websocket import FyersWebSocketManager

    tick = FyersWebSocketManager.normalize_tick(
        '{"symbol":"NSE:NIFTY50-INDEX","ltp":24150.5,"vol_traded_today":100,"oi":5000}'
    )
    assert tick["symbol"] == "NSE:NIFTY50-INDEX"
    assert tick["ltp"] == "24150.5"
    assert tick["oi"] == 5000
