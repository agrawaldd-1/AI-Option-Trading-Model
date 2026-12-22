from dataclasses import dataclass

from app.core.config import Settings, get_settings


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
