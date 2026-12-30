from collections.abc import Generator
from urllib.parse import urlparse

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings

settings = get_settings()


def build_connect_args(s: Settings) -> dict[str, object]:
    """Enforce TLS verification and connect timeout for remote/cloud PostgreSQL."""
    args: dict[str, object] = {}
    url = s.DATABASE_URL or ""
    if url.startswith("postgresql"):
        args["connect_timeout"] = 10
        host = (urlparse(url.replace("postgresql+psycopg://", "postgresql://")).hostname or "").lower()
        is_local = host in ("", "localhost", "127.0.0.1", "postgres")
        if (s.DB_PROFILE == "CLOUD_OPERATIONAL" or s.APP_ENV in ("production", "staging")) and not is_local:
            if "sslmode=" not in url:
                args["sslmode"] = "require"
    return args


engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_recycle=settings.DB_POOL_RECYCLE,
    connect_args=build_connect_args(settings),
    future=True,
)

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
    class_=Session,
)


def get_db() -> Generator[Session, None, None]:
    """Yield a synchronous SQLAlchemy session and ensure cleanup."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
