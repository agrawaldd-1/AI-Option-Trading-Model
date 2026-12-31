from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized application settings loaded from environment / .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    APP_NAME: str = "NIFTY Options AI"
    APP_VERSION: str = "0.1.0"
    APP_ENV: Literal["development", "staging", "production", "test"] = "development"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"
    SECRET_KEY: str = Field(default="dev-only-change-before-production", min_length=8)
    DATABASE_URL: str = (
        "postgresql+psycopg://nifty_user:nifty_dev_password@localhost:5432/nifty_options_ai"
    )
    DB_PROFILE: Literal["LOCAL_RESEARCH", "CLOUD_OPERATIONAL"] = "LOCAL_RESEARCH"
    DB_POOL_SIZE: int = Field(default=3, ge=1, le=20)
    DB_MAX_OVERFLOW: int = Field(default=2, ge=0, le=20)
    DB_POOL_RECYCLE: int = Field(default=300, ge=30, le=3600)
    MEMORY_WARN_MB: float = Field(default=420.0, ge=64.0, le=8192.0)
    DB_STORAGE_WARN_MB: float = Field(default=800.0, ge=50.0, le=100000.0)
    DB_STORAGE_CRITICAL_MB: float = Field(default=920.0, ge=50.0, le=100000.0)
    CORS_ORIGINS: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # Safety lock: live trading is disabled in V1
    LIVE_TRADING_ENABLED: bool = False
    RISK_OPERATOR_API_KEY: str = Field(default="dev-risk-operator-key-change-me", min_length=12)
    RISK_OPERATOR_ID: str = "VERIFIED_RISK_OPERATOR"

    # Market Data Provider Settings (Phase 2)
    MARKET_DATA_PROVIDER: str = "fyers"
    FYERS_CLIENT_ID: str = ""
    FYERS_SECRET_KEY: str = ""
    FYERS_REDIRECT_URI: str = ""
    FYERS_ACCESS_TOKEN: str = ""
    FYERS_TOKEN_ENCRYPTION_KEY: str = ""
    FYERS_API_BASE_URL: str = "https://api-t1.fyers.in/api/v3"
    FYERS_DATA_API_BASE_URL: str = "https://api-t1.fyers.in/data"
    FYERS_WEBSOCKET_ENABLED: bool = False
    FYERS_DATA_ENABLED: bool = False
    FYERS_ORDER_EXECUTION_ENABLED: bool = False
    LIVE_PIPELINE_INFERENCE_ENABLED: bool = False
    FYERS_PLAN_TIER: Literal["STANDARD", "PRIME"] = "STANDARD"

    MARKET_DATA_TIMEZONE: str = "Asia/Kolkata"
    MARKET_DATA_REQUEST_TIMEOUT: int = Field(default=30, ge=1, le=120)
    MARKET_DATA_MAX_RETRIES: int = Field(default=3, ge=0, le=10)

    # Telegram Monitoring Settings (Phase 16A)
    TELEGRAM_BOT_TOKEN: str = ""
    TELEGRAM_CHAT_ID: str = ""
    TELEGRAM_ALERTS_ENABLED: bool = False
    TELEGRAM_ALLOWED_CHAT_IDS: list[str] = Field(default_factory=list)
    TELEGRAM_ALLOWED_USER_IDS: list[str] = Field(default_factory=list)
    TELEGRAM_WEBHOOK_SECRET: str = ""
    TELEGRAM_REQUEST_TIMEOUT: int = Field(default=10, ge=1, le=30)
    TELEGRAM_MAX_RETRIES: int = Field(default=3, ge=0, le=5)
    TELEGRAM_RATE_LIMIT_PER_MIN: int = Field(default=20, ge=1, le=60)
    TELEGRAM_DEDUP_WINDOW_SEC: int = Field(default=300, ge=0, le=3600)

    # Cloud Scheduler Settings (Phase 17A)
    SCHEDULER_SECRET: str = ""
    SCHEDULER_REPLAY_WINDOW_SEC: int = Field(default=300, ge=30, le=900)

    # Paper Trading Settings (Phase 15.1/15.3 - separately authorized, disabled by default)
    PAPER_TRADING_ENABLED: bool = False
    PAPER_SESSION_AUTHORIZED: bool = False
    PAPER_TRADING_DEFAULT_CAPITAL_INR: float = Field(default=500000.0, gt=0)
    PAPER_ENTRY_START_IST: str = "09:45"
    PAPER_EXECUTION_QUOTE_FRESHNESS_MAX_SECONDS: float = Field(default=15.0, gt=0.0, le=60.0)

    @field_validator("CORS_ORIGINS", "TELEGRAM_ALLOWED_CHAT_IDS", "TELEGRAM_ALLOWED_USER_IDS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @model_validator(mode="after")
    def validate_production_settings(self) -> "Settings":
        if self.APP_ENV in ("production", "staging"):
            if self.SECRET_KEY == "dev-only-change-before-production" or len(self.SECRET_KEY) < 32:
                raise ValueError(
                    "Production requires a strong SECRET_KEY (>= 32 chars) via environment."
                )
            if (
                self.RISK_OPERATOR_API_KEY == "dev-risk-operator-key-change-me"
                or self.RISK_OPERATOR_API_KEY == self.SECRET_KEY
                or len(self.RISK_OPERATOR_API_KEY) < 24
            ):
                raise ValueError(
                    "Production/staging requires a strong RISK_OPERATOR_API_KEY (>= 24 chars, distinct from SECRET_KEY)."
                )
            if (
                not self.FYERS_TOKEN_ENCRYPTION_KEY
                or self.FYERS_TOKEN_ENCRYPTION_KEY == self.SECRET_KEY
                or len(self.FYERS_TOKEN_ENCRYPTION_KEY) < 32
            ):
                raise ValueError(
                    "Production/staging requires a dedicated FYERS_TOKEN_ENCRYPTION_KEY (>= 32 chars, distinct from SECRET_KEY)."
                )
            if self.DEBUG:
                raise ValueError("DEBUG must be False in production.")
        if self.LIVE_TRADING_ENABLED:
            raise ValueError("LIVE_TRADING_ENABLED cannot be True in V1.")
        if self.FYERS_ORDER_EXECUTION_ENABLED:
            raise ValueError("FYERS_ORDER_EXECUTION_ENABLED cannot be True in Phase 14 (market data only).")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
