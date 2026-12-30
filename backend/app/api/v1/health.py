from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.v1.risk import require_risk_auth
from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.db.session import get_db
from app.services.monitoring.telemetry import get_db_storage_telemetry, get_memory_telemetry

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


@router.api_route("/health", methods=["GET", "HEAD"], response_model=HealthResponse, status_code=status.HTTP_200_OK)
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


@router.api_route("/health/live", methods=["GET", "HEAD"], status_code=status.HTTP_200_OK)
def health_live(settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    """Minimal public liveness probe."""
    return {
        "status": "ok",
        "live_trading_enabled": settings.LIVE_TRADING_ENABLED,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.api_route("/health/ready", methods=["GET", "HEAD"], response_model=None, status_code=status.HTTP_200_OK)
def health_ready(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JSONResponse | dict[str, Any]:
    """Minimal public readiness probe verifying database connectivity."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "database": "disconnected", "live_trading_enabled": settings.LIVE_TRADING_ENABLED},
        )
    return {
        "status": "ready",
        "database": "connected",
        "live_trading_enabled": settings.LIVE_TRADING_ENABLED,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/health/telemetry", dependencies=[Depends(require_risk_auth)])
def health_telemetry(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Authenticated operational memory and database storage telemetry."""
    mem = get_memory_telemetry()
    db_stat = get_db_storage_telemetry(db)
    return {
        "status": "ok",
        "environment": settings.APP_ENV,
        "memory": mem,
        "memory_warn_mb": settings.MEMORY_WARN_MB,
        "database": db_stat,
        "db_storage_warn_mb": settings.DB_STORAGE_WARN_MB,
        "live_trading_enabled": settings.LIVE_TRADING_ENABLED,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
