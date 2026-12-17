from datetime import datetime, timezone

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.db.session import get_db

logger = get_logger(__name__)
router = APIRouter(tags=["Health"])


class HealthResponse(BaseModel):
    status: str
    app_name: str
    version: str
    environment: str
    database: str
    live_trading_enabled: bool
    timestamp: str


@router.get("/health", response_model=HealthResponse, status_code=status.HTTP_200_OK)
def health_check(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HealthResponse | JSONResponse:
    """Verify API availability and PostgreSQL database connectivity."""
    db_status = "connected"
    http_status = status.HTTP_200_OK
    overall_status = "ok"

    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        logger.error("Database health check failed: %s", exc.__class__.__name__)
        db_status = "disconnected"
        overall_status = "degraded"
        http_status = status.HTTP_503_SERVICE_UNAVAILABLE

    payload = HealthResponse(
        status=overall_status,
        app_name=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.APP_ENV,
        database=db_status,
        live_trading_enabled=settings.LIVE_TRADING_ENABLED,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )

    if http_status != status.HTTP_200_OK:
        return JSONResponse(status_code=http_status, content=payload.model_dump())
    return payload
