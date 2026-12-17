from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings


def test_root_endpoint(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["app"] == "NIFTY Options AI"
    assert data["health"] == "/api/v1/health"
    assert data["live_trading_enabled"] is False


def test_health_endpoint_ok(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["database"] == "connected"
    assert data["live_trading_enabled"] is False
    assert "timestamp" in data


def test_health_endpoint_db_failure(client: TestClient, mock_db_session: MagicMock) -> None:
    mock_db_session.execute.side_effect = SQLAlchemyError("connection refused")
    response = client.get("/api/v1/health")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "degraded"
    assert data["database"] == "disconnected"


def test_openapi_docs_available(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    assert client.get("/redoc").status_code == 200


def test_production_settings_reject_default_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(
            APP_ENV="production",
            DEBUG=False,
            SECRET_KEY="dev-only-change-before-production",
        )


def test_live_trading_cannot_be_enabled_in_v1() -> None:
    with pytest.raises(ValidationError):
        Settings(LIVE_TRADING_ENABLED=True)
