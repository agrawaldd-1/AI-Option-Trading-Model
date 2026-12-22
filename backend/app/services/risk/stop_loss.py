import math
from typing import Any

from app.services.risk.configuration import RiskConfig
from app.services.risk.schemas import SpotContextInput


def compute_stop_loss(
    *,
    entry_price: float,
    strategy_direction: str,
    spot_ctx: SpotContextInput,
    cfg: RiskConfig,
    method: str | None = None,
) -> tuple[bool, list[str], dict[str, Any]]:
    """
    Compute option-premium stop-loss and separate NIFTY spot invalidation level.
    Note: Stop-loss levels do not guarantee maximum realized losses under gaps/illiquidity.
    """
    sl_cfg = cfg.stop_loss
    chosen = (method or sl_cfg.default_method).upper()
    if entry_price <= 0 or not math.isfinite(entry_price):
        return False, ["INVALID_ENTRY_PRICE_FOR_STOP_LOSS"], {}

    is_call = strategy_direction == "BUY_CE"
    spot = spot_ctx.spot_price
    delta = spot_ctx.delta_estimate

    spot_invalidation: float | None = None
    prem_stop: float | None = None

    if chosen in ("FIXED_PCT", "OPTION_PREMIUM"):
        prem_stop = entry_price * (1.0 - sl_cfg.fixed_pct)
        spot_move = (entry_price - prem_stop) / max(delta, 0.1)
        spot_invalidation = spot - spot_move if is_call else spot + spot_move
    elif chosen == "ATR":
        if spot_ctx.atr_5m is None or spot_ctx.atr_5m <= 0:
            return False, ["UNAVAILABLE_ATR_FOR_STOP_LOSS"], {}
        spot_dist = spot_ctx.atr_5m * sl_cfg.atr_multiplier
        spot_invalidation = spot - spot_dist if is_call else spot + spot_dist
        prem_stop = entry_price - (spot_dist * delta)
    elif chosen == "MARKET_STRUCTURE":
        if spot_ctx.structure_invalidation_level is None:
            return False, ["UNAVAILABLE_STRUCTURE_INVALIDATION"], {}
        spot_invalidation = spot_ctx.structure_invalidation_level
        spot_dist = (spot - spot_invalidation) if is_call else (spot_invalidation - spot)
        if spot_dist <= 0:
            return False, ["INVALID_STRUCTURE_STOP_GEOMETRY"], {}
        prem_stop = entry_price - (spot_dist * delta)
    elif chosen == "SWING":
        lvl = spot_ctx.swing_low if is_call else spot_ctx.swing_high
        if lvl is None:
            return False, ["UNAVAILABLE_SWING_INVALIDATION"], {}
        spot_invalidation = lvl
        spot_dist = (spot - spot_invalidation) if is_call else (spot_invalidation - spot)
        if spot_dist <= 0:
            return False, ["INVALID_SWING_STOP_GEOMETRY"], {}
        prem_stop = entry_price - (spot_dist * delta)
    elif chosen == "HYBRID":
        pct_stop = entry_price * (1.0 - sl_cfg.fixed_pct)
        candidates = [pct_stop]
        if spot_ctx.atr_5m and spot_ctx.atr_5m > 0:
            candidates.append(entry_price - (spot_ctx.atr_5m * sl_cfg.atr_multiplier * delta))
        if spot_ctx.structure_invalidation_level is not None:
            sd = (spot - spot_ctx.structure_invalidation_level) if is_call else (spot_ctx.structure_invalidation_level - spot)
            if sd > 0:
                candidates.append(entry_price - (sd * delta))
        prem_stop = max(candidates)
        prem_stop = min(prem_stop, entry_price * (1.0 - sl_cfg.min_premium_stop_pct))
        prem_stop = max(prem_stop, entry_price * (1.0 - sl_cfg.max_premium_stop_pct))
        spot_move = (entry_price - prem_stop) / max(delta, 0.1)
        spot_invalidation = spot - spot_move if is_call else spot + spot_move
    elif chosen == "TIME_BASED":
        prem_stop = entry_price * (1.0 - sl_cfg.fixed_pct)
        spot_move = (entry_price - prem_stop) / max(delta, 0.1)
        spot_invalidation = spot - spot_move if is_call else spot + spot_move
    else:
        return False, [f"UNSUPPORTED_STOP_LOSS_METHOD:{chosen}"], {}

    if prem_stop is None or not math.isfinite(prem_stop) or prem_stop <= 0 or prem_stop >= entry_price:
        return False, ["INVALID_COMPUTED_PREMIUM_STOP_LOSS"], {}

    return (
        True,
        [],
        {
            "method": chosen,
            "option_premium_stop_loss": round(float(prem_stop), 2),
            "spot_invalidation_level": round(float(spot_invalidation), 2) if spot_invalidation else None,
            "stop_distance_premium": round(float(entry_price - prem_stop), 2),
            "max_holding_minutes": sl_cfg.max_holding_minutes,
            "stop_guarantee_disclaimer": "Stop-loss does not guarantee maximum realized loss under gaps or illiquidity.",
        },
    )
