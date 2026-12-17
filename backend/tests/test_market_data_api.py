from datetime import date, datetime, timezone
from decimal import Decimal

import httpx
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.api.v1.market_data import get_provider
from app.market_data.providers.fyers.client import FyersProvider
from app.main import app


def test_market_data_endpoints_with_mocked_provider(client: TestClient) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/expired-options/expiries"):
            return httpx.Response(200, json={"s": "ok", "expiries": ["2025-11-27"]})
        return httpx.Response(200, json={"s": "ok", "data": {"fy_id": "FY_TEST"}})

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    mock_provider = FyersProvider(
        Settings(FYERS_CLIENT_ID="APP-1", FYERS_ACCESS_TOKEN="tok"),
        http_client=http_client,
    )
    app.dependency_overrides[get_provider] = lambda: mock_provider

    try:
        res_prov = client.get("/api/v1/market-data/providers")
        assert res_prov.status_code == 200
        assert res_prov.json()["active_provider"] == "fyers"

        res_status = client.get("/api/v1/market-data/providers/status")
        assert res_status.status_code == 200
        assert res_status.json()["configured"] is True

        res_conn = client.post("/api/v1/market-data/providers/test-connection")
        assert res_conn.status_code == 200
        assert res_conn.json()["connected"] is True

        res_exp = client.get("/api/v1/market-data/instruments/expiries?source=provider")
        assert res_exp.status_code == 200
        assert res_exp.json()["expiries"] == ["2025-11-27"]

        # Date validation error: start_date > end_date
        bad_ingest = client.post(
            "/api/v1/market-data/ingestion/historical",
            json={
                "symbol": "NSE:NIFTY50-INDEX",
                "timeframe": "5m",
                "start_date": "2025-11-10",
                "end_date": "2025-11-01",
            },
        )
        assert bad_ingest.status_code == 422
    finally:
        app.dependency_overrides.pop(get_provider, None)
