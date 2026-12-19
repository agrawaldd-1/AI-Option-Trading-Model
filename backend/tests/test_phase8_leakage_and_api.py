from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.main import app
from app.services.options.configuration import load_options_analysis_config
from app.services.options.historical_access import get_point_in_time_eod_date

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _pg_available() -> bool:
    if "postgresql" not in get_settings().DATABASE_URL:
        return False
    try:
        db = SessionLocal()
        db.execute(text("SELECT 1"))
        db.close()
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _pg_available(), reason="PostgreSQL database not available")
def test_eod_inaccessible_before_1800_ist_and_options_api() -> None:
    db = SessionLocal()
    client = TestClient(app)
    try:
        cfg = load_options_analysis_config()
        # At 2025-11-20 14:00 IST (before 18:00 IST EOD pub), 2025-11-20 EOD must NOT be accessible
        midday = datetime(2025, 11, 20, 14, 0, tzinfo=IST).astimezone(UTC)
        t_date, is_lagged = get_point_in_time_eod_date(db, "NIFTY", midday, cfg, allow_lagged_context=True)
        if t_date is not None:
            assert t_date < date(2025, 11, 20)
            assert is_lagged is True

        # Coverage endpoint
        cov = client.get("/api/v1/options/coverage")
        assert cov.status_code == 200
        assert cov.json()["live_quotes_available"] is False

        # Live mode blocked when FYERS deferred
        sel = client.post(
            "/api/v1/options/select-contract",
            json={
                "underlying": "NIFTY",
                "requested_option_type": "CE",
                "decision_timestamp": midday.isoformat(),
                "operating_mode": "LIVE_QUOTE_ANALYSIS",
            },
        )
        assert sel.status_code == 200
        body = sel.json()
        assert body["selection_status"] == "DATA_UNAVAILABLE"
        assert body["execution_authorized"] is False
        assert body["confidence_probability"] is None
    finally:
        db.close()
