from typing import Any

from app.services.intraday_setups.base import SetupDefinition
from app.services.intraday_setups.registry import SETUP_REGISTRY


def detect_opening_range_breakout(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    bar = ctx["bar"]
    feats = ctx["features"]
    if not feats:
        return None
    orh = feats.get("orh_15")
    orl = feats.get("orl_15")
    atr = feats.get("atr_14")
    if orh is None or orl is None:
        return None

    orh_f, orl_f = float(orh), float(orl)
    min_break = (float(atr) * float(params.get("min_break_atr", 0.10))) if atr else 0.0

    if bar.close > orh_f + min_break:
        return {
            "direction": "BULLISH",
            "status": "CONFIRMED",
            "reference_level": orh_f,
            "confirmation_level": orh_f,
            "invalidation_level": orl_f,
            "evidence": [f"close={bar.close:.2f} > orh_15={orh_f:.2f} + {min_break:.2f}"],
        }
    if bar.close < orl_f - min_break:
        return {
            "direction": "BEARISH",
            "status": "CONFIRMED",
            "reference_level": orl_f,
            "confirmation_level": orl_f,
            "invalidation_level": orh_f,
            "evidence": [f"close={bar.close:.2f} < orl_15={orl_f:.2f} - {min_break:.2f}"],
        }
    return None


SETUP_REGISTRY.register(
    SetupDefinition(
        setup_name="OPENING_RANGE_BREAKOUT",
        setup_group="OPENING_RANGE_BREAKOUT",
        directional_hypothesis="Breakout beyond completed 15m Opening Range High/Low",
        required_regime="ANY",
        required_data=("orh_15", "orl_15", "atr_14"),
        version="1.0.0",
        description="Detects close outside completed 5m-backed 15m Opening Range.",
    ),
    detect_opening_range_breakout,
)
