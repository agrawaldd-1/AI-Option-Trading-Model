import math
from typing import Any

from app.services.risk.configuration import RiskConfig
from app.services.risk.schemas import SpotContextInput


def compute_targets(
    *,
    entry_price: float,
    stop_loss_price: float,
    strategy_direction: str,
    spot_ctx: SpotContextInput,
    cfg: RiskConfig,
    method: str | None = None,
) -> tuple[bool, list[str], dict[str, Any]]:
    t_cfg = cfg.targets
    chosen = (method or t_cfg.default_method).upper()
    risk_dist = entry_price - stop_loss_price
    if risk_dist <= 0 or not math.isfinite(risk_dist):
        return False, ["INVALID_RISK_DISTANCE_FOR_TARGET"], {}

    is_call = strategy_direction == "BUY_CE"
    spot = spot_ctx.spot_price
    delta = spot_ctx.delta_estimate
    target_px: float | None = None
    spot_target: float | None = None

    if chosen in ("RISK_MULTIPLE", "OPTION_PREMIUM"):
        target_px = entry_price + (risk_dist * t_cfg.risk_multiple)
        spot_move = (target_px - entry_price) / max(delta, 0.1)
        spot_target = spot + spot_move if is_call else spot - spot_move
    elif chosen == "ATR_EXPANSION":
        if not spot_ctx.atr_5m or spot_ctx.atr_5m <= 0:
            return False, ["UNAVAILABLE_ATR_FOR_TARGET"], {}
        sm = spot_ctx.atr_5m * t_cfg.atr_expansion_multiplier
        spot_target = spot + sm if is_call else spot - sm
        target_px = entry_price + (sm * delta)
    elif chosen == "SWING":
        lvl = spot_ctx.swing_high if is_call else spot_ctx.swing_low
        if lvl is None:
            return False, ["UNAVAILABLE_SWING_TARGET"], {}
        spot_target = lvl
        sm = (lvl - spot) if is_call else (spot - lvl)
        if sm <= 0:
            return False, ["INVALID_SWING_TARGET_GEOMETRY"], {}
        target_px = entry_price + (sm * delta)
    elif chosen == "SUPPORT_RESISTANCE":
        lvl = spot_ctx.resistance_level if is_call else spot_ctx.support_level
        if lvl is None:
            return False, ["UNAVAILABLE_SR_TARGET"], {}
        spot_target = lvl
        sm = (lvl - spot) if is_call else (spot - lvl)
        if sm <= 0:
            return False, ["INVALID_SR_TARGET_GEOMETRY"], {}
        target_px = entry_price + (sm * delta)
    elif chosen == "LIQUIDITY_ZONE":
        if spot_ctx.liquidity_zone_target is None:
            return False, ["UNAVAILABLE_LIQUIDITY_ZONE_TARGET"], {}
        spot_target = spot_ctx.liquidity_zone_target
        sm = (spot_target - spot) if is_call else (spot - spot_target)
        if sm <= 0:
            return False, ["INVALID_LIQUIDITY_TARGET_GEOMETRY"], {}
        target_px = entry_price + (sm * delta)
    else:
        return False, [f"UNSUPPORTED_TARGET_METHOD:{chosen}"], {}

    if target_px is None or not math.isfinite(target_px) or target_px <= entry_price:
        return False, ["INVALID_COMPUTED_TARGET_PRICE"], {}

    t1 = round(entry_price + 0.5 * (target_px - entry_price), 2)
    t2 = round(float(target_px), 2)
    return (
        True,
        [],
        {
            "method": chosen,
            "primary_target_price": t2,
            "spot_target_level": round(float(spot_target), 2) if spot_target else None,
            "multiple_targets": [
                {"label": "T1_PARTIAL", "price": t1, "booking_ratio": t_cfg.partial_booking_ratio},
                {"label": "T2_FINAL", "price": t2, "booking_ratio": round(1.0 - t_cfg.partial_booking_ratio, 2)},
            ],
            "breakeven_stop_interface": {
                "enabled": t_cfg.enable_breakeven_interface,
                "trigger_price": t1,
                "adjusted_stop_price": round(entry_price, 2),
            },
            "trailing_stop_interface": {
                "enabled": t_cfg.enable_trailing_interface,
                "activation_price": t1,
                "trail_distance_premium": round(risk_dist * 0.5, 2),
            },
        },
    )
