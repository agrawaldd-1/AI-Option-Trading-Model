from typing import Any

from app.services.strategies.base import DirectionalBias


def evaluate_timeframe_bias(
    features: dict[str, Any] | None,
    structure_state: str | None = None,
) -> tuple[DirectionalBias, list[str]]:
    """
    Derive deterministic directional bias from completed Phase 4 features and Phase 6 structure state.
    Treats correlated technical indicators (EMA ribbon + Supertrend) as a single indicator family
    and never guesses when required inputs are absent.
    """
    if not features:
        return "UNCERTAIN", ["features_unavailable"]

    ribbon = features.get("ema_ribbon_alignment")
    st_dir = features.get("supertrend_direction")
    if ribbon is None and st_dir is None:
        return "UNCERTAIN", ["indicator_warmup_incomplete"]

    ev: list[str] = []
    ind_dir: DirectionalBias = "NEUTRAL"
    if ribbon == "BULLISH" and st_dir == 1:
        ind_dir = "BULLISH"
        ev.append("indicator_family=BULLISH(ema_ribbon+supertrend)")
    elif ribbon == "BEARISH" and st_dir == -1:
        ind_dir = "BEARISH"
        ev.append("indicator_family=BEARISH(ema_ribbon+supertrend)")
    elif ribbon == "BULLISH" and st_dir is None:
        ind_dir = "BULLISH"
        ev.append("indicator_family=BULLISH(ema_ribbon)")
    elif ribbon == "BEARISH" and st_dir is None:
        ind_dir = "BEARISH"
        ev.append("indicator_family=BEARISH(ema_ribbon)")
    elif st_dir == 1 and ribbon in (None, "NEUTRAL"):
        ind_dir = "BULLISH"
        ev.append("indicator_family=BULLISH(supertrend)")
    elif st_dir == -1 and ribbon in (None, "NEUTRAL"):
        ind_dir = "BEARISH"
        ev.append("indicator_family=BEARISH(supertrend)")
    else:
        ev.append("indicator_family=NEUTRAL")

    struct_dir: DirectionalBias = "NEUTRAL"
    if structure_state == "BULLISH":
        struct_dir = "BULLISH"
        ev.append("structure=BULLISH")
    elif structure_state == "BEARISH":
        struct_dir = "BEARISH"
        ev.append("structure=BEARISH")
    elif structure_state == "SIDEWAYS":
        struct_dir = "NEUTRAL"
        ev.append("structure=SIDEWAYS")
    elif structure_state == "UNCERTAIN" or not structure_state:
        struct_dir = "UNCERTAIN"
        ev.append("structure=UNCERTAIN")

    if ind_dir in ("BULLISH", "BEARISH") and struct_dir in ("BULLISH", "BEARISH") and ind_dir != struct_dir:
        return "NEUTRAL", ev
    if ind_dir in ("BULLISH", "BEARISH"):
        return ind_dir, ev
    if struct_dir in ("BULLISH", "BEARISH"):
        return struct_dir, ev
    return "NEUTRAL", ev
