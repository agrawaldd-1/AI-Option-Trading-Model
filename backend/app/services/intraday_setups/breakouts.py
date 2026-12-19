from typing import Any

from app.services.intraday_setups.base import SetupDefinition
from app.services.intraday_setups.registry import SETUP_REGISTRY


def detect_pdh_breakout(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    bar = ctx["bar"]
    prev_bar = ctx.get("prev_bar")
    feats = ctx["features"]
    if not feats or feats.get("pdh") is None:
        return None
    pdh = float(feats["pdh"])
    atr = float(feats["atr_14"]) if feats.get("atr_14") else 0.0
    min_break = atr * float(params.get("min_break_atr", 0.10))
    if bar.close > pdh + min_break and (prev_bar is None or prev_bar.close <= pdh + min_break):
        return {
            "direction": "BULLISH",
            "status": "CONFIRMED",
            "reference_level": pdh,
            "confirmation_level": pdh,
            "invalidation_level": pdh - max(atr * 0.5, 1e-4),
            "evidence": [f"close={bar.close:.2f} broke above PDH={pdh:.2f}"],
        }
    return None


def detect_pdl_breakdown(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    bar = ctx["bar"]
    prev_bar = ctx.get("prev_bar")
    feats = ctx["features"]
    if not feats or feats.get("pdl") is None:
        return None
    pdl = float(feats["pdl"])
    atr = float(feats["atr_14"]) if feats.get("atr_14") else 0.0
    min_break = atr * float(params.get("min_break_atr", 0.10))
    if bar.close < pdl - min_break and (prev_bar is None or prev_bar.close >= pdl - min_break):
        return {
            "direction": "BEARISH",
            "status": "CONFIRMED",
            "reference_level": pdl,
            "confirmation_level": pdl,
            "invalidation_level": pdl + max(atr * 0.5, 1e-4),
            "evidence": [f"close={bar.close:.2f} broke below PDL={pdl:.2f}"],
        }
    return None


def detect_range_breakout(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    bars = ctx["bars"]
    bar_idx = ctx["bar_idx"]
    feats = ctx["features"]
    lookback = int(params.get("range_lookback_bars", 12))
    if bar_idx < lookback or not feats or not feats.get("atr_14"):
        return None
    atr = float(feats["atr_14"])
    if atr <= 0:
        return None
    window = bars[bar_idx - lookback : bar_idx]
    r_high = max(b.high for b in window)
    r_low = min(b.low for b in window)
    if (r_high - r_low) / atr > float(params.get("max_range_atr", 2.5)):
        return None
    bar = bars[bar_idx]
    if bar.close > r_high:
        return {
            "direction": "BULLISH",
            "status": "CONFIRMED",
            "reference_level": r_high,
            "confirmation_level": r_high,
            "invalidation_level": r_low,
            "evidence": [f"close={bar.close:.2f} > consolidation_high={r_high:.2f} (lookback={lookback})"],
        }
    if bar.close < r_low:
        return {
            "direction": "BEARISH",
            "status": "CONFIRMED",
            "reference_level": r_low,
            "confirmation_level": r_low,
            "invalidation_level": r_high,
            "evidence": [f"close={bar.close:.2f} < consolidation_low={r_low:.2f} (lookback={lookback})"],
        }
    return None


SETUP_REGISTRY.register(
    SetupDefinition(
        setup_name="PDH_BREAKOUT",
        setup_group="OPENING_RANGE_BREAKOUT",
        directional_hypothesis="Bullish breakout above Previous Day High",
        required_regime="ANY",
        required_data=("pdh", "atr_14"),
        version="1.0.0",
        description="Confirmed close above previously completed session PDH.",
    ),
    detect_pdh_breakout,
)
SETUP_REGISTRY.register(
    SetupDefinition(
        setup_name="PDL_BREAKDOWN",
        setup_group="OPENING_RANGE_BREAKOUT",
        directional_hypothesis="Bearish breakdown below Previous Day Low",
        required_regime="ANY",
        required_data=("pdl", "atr_14"),
        version="1.0.0",
        description="Confirmed close below previously completed session PDL.",
    ),
    detect_pdl_breakdown,
)
SETUP_REGISTRY.register(
    SetupDefinition(
        setup_name="RANGE_BREAKOUT",
        setup_group="OPENING_RANGE_BREAKOUT",
        directional_hypothesis="Expansion out of a tight multi-bar consolidation range",
        required_regime="SIDEWAYS_TO_TREND",
        required_data=("atr_14",),
        version="1.0.0",
        description="Close beyond ATR-bounded consolidation high/low.",
    ),
    detect_range_breakout,
)
