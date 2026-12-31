from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.router import api_router
from app.core.config import get_settings
from app.core.logging import get_logger, setup_logging
from app.db.session import SessionLocal
from app.services.notifications.paper_notifications import get_paper_outbox_dispatcher
from app.services.notifications.telegram import get_telegram_notifier

settings = get_settings()
setup_logging(settings.LOG_LEVEL)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Log application lifecycle events and manage bounded notification dispatcher."""
    logger.info(
        "Starting %s v%s (env=%s, live_trading=%s)",
        settings.APP_NAME,
        settings.APP_VERSION,
        settings.APP_ENV,
        settings.LIVE_TRADING_ENABLED,
    )
    if settings.APP_ENV != "test" and settings.TELEGRAM_ALERTS_ENABLED:
        get_paper_outbox_dispatcher().start(session_factory=SessionLocal, settings=settings)
    get_telegram_notifier().notify_event(
        "SYSTEM_STARTUP",
        {"env": settings.APP_ENV, "version": settings.APP_VERSION, "live_trading": settings.LIVE_TRADING_ENABLED},
        dedup_key="SYSTEM_STARTUP",
    )
    yield
    get_paper_outbox_dispatcher().stop()
    get_telegram_notifier().notify_event("CLEAN_SHUTDOWN", {"env": settings.APP_ENV}, dedup_key="CLEAN_SHUTDOWN")
    logger.info("Shutting down %s", settings.APP_NAME)


def create_application() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        debug=settings.DEBUG,
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(api_router, prefix=settings.API_V1_PREFIX)

    @app.get("/", tags=["Root"])
    def root() -> dict[str, str | bool]:
        return {
            "app": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "environment": settings.APP_ENV,
            "docs": "/docs",
            "health": f"{settings.API_V1_PREFIX}/health",
            "live_trading_enabled": settings.LIVE_TRADING_ENABLED,
        }

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s: %s", request.method, request.url.path, exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error"},
        )

    return app


app = create_application()
