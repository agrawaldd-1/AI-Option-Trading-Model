from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.db.session import get_db
from app.main import app


@pytest.fixture
def mock_db_session() -> MagicMock:
    """Provide a mocked SQLAlchemy session for unit tests."""
    session = MagicMock()
    session.execute.return_value = 1
    return session


@pytest.fixture
def client(mock_db_session: MagicMock) -> Generator[TestClient, None, None]:
    """FastAPI TestClient with overridden database session."""

    def override_get_db() -> Generator[MagicMock, None, None]:
        yield mock_db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
