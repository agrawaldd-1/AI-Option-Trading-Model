from typing import Any

from app.services.strategies.base import DirectionalBias


def evaluate_timeframe_bias(
    features: dict[str, Any] | None,
    structure_state: str | None = None,
) -> tuple[DirectionalBias, list[str]]:
    """
    Derive deterministic directional bias from completed Phase 4 features and Phase 6 structure state.
    Never guesses when inputs are absent.
    """
    if not features and (not structure_state or structure_state == "UNCERTAIN"):
        return "UNCERTAIN", ["htf_inputs_unavailable"]

    bull_pts = 0
    bear_pts = 0
    ev: list[str] = []

    if features:
        ribbon = features.get("ema_ribbon_alignment")
        if ribbon == "BULLISH":
            bull_pts += 1
            ev.append("ema_ribbon=BULLISH")
        elif ribbon == "BEARISH":
            bear_pts += 1
            ev.append("ema_ribbon=BEARISH")

        st_dir = features.get("supertrend_direction")
        if st_dir == 1:
            bull_pts += 1
            ev.append("supertrend=BULLISH")
        elif st_dir == -1:
            bear_pts += 1
            ev.append("supertrend=BEARISH")

    if structure_state == "BULLISH":
        bull_pts += 1
        ev.append("structure=BULLISH")
    elif structure_state == "BEARISH":
        bear_pts += 1
        ev.append("structure=BEARISH")
    elif structure_state == "SIDEWAYS":
        ev.append("structure=SIDEWAYS")

    if bull_pts > bear_pts and bull_pts >= 2:
        return "BULLISH", ev
    if bear_pts > bull_pts and bear_pts >= 2:
        return "BEARISH", ev
    if bull_pts > 0 and bear_pts > 0:
        return "NEUTRAL", ev
    if bull_pts == 1 and bear_pts == 0:
        return "BULLISH", ev
    if bear_pts == 1 and bull_pts == 0:
        return "BEARISH", ev
    return "NEUTRAL", ev
