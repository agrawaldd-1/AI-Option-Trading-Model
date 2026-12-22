from dataclasses import dataclass

from app.core.config import Settings, get_settings

READ_ONLY_ALLOWED_ENDPOINTS: frozenset[str] = frozenset(
    {
        "/profile",
        "/quotes",
        "/depth",
        "/history",
        "/options-chain-v3",
        "/expired-options/expiries",
        "/expired-options/contracts",
        "/expired-options/history",
    }
)

PROHIBITED_ORDER_KEYWORDS: tuple[str, ...] = (
    "/orders",
    "/positions",
    "/holdings",
    "/tradebook",
    "/funds",
    "place_order",
    "modify_order",
    "cancel_order",
)


@dataclass(frozen=True)
class FyersPlanLimits:
    plan_tier: str
    expired_fo_daily_requests: int
    ws_max_symbols: int
    rest_requests_per_second: int


def get_fyers_plan_limits(settings: Settings | None = None) -> FyersPlanLimits:
    s = settings or get_settings()
    if s.FYERS_ORDER_EXECUTION_ENABLED or s.LIVE_TRADING_ENABLED:
        raise ValueError("FYERS order execution and live trading are prohibited in Phase 14.")
    if s.FYERS_PLAN_TIER == "PRIME":
        return FyersPlanLimits(plan_tier="PRIME", expired_fo_daily_requests=100, ws_max_symbols=500, rest_requests_per_second=10)
    return FyersPlanLimits(plan_tier="STANDARD", expired_fo_daily_requests=10, ws_max_symbols=200, rest_requests_per_second=5)


def assert_read_only_endpoint(method: str, url: str) -> None:
    lower_url = url.lower()
    if any(kw in lower_url for kw in PROHIBITED_ORDER_KEYWORDS):
        raise PermissionError(f"ORDER_EXECUTION_PROHIBITED:{url}")
    if method.upper() != "GET":
        raise PermissionError(f"NON_READ_ONLY_METHOD_PROHIBITED:{method}:{url}")
    if not any(lower_url.endswith(ep) for ep in READ_ONLY_ALLOWED_ENDPOINTS):
        raise PermissionError(f"ENDPOINT_NOT_IN_READ_ONLY_ALLOWLIST:{url}")
