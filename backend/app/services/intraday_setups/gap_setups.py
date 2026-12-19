from typing import Any

from app.services.intraday_setups.base import SetupDefinition
from app.services.intraday_setups.registry import SETUP_REGISTRY


def _gap_context(feats: dict[str, Any] | None) -> tuple[float, float, float] | None:
    if not feats:
        return None
    pdc = feats.get("pdc")
    day_open = feats.get("day_open")
    gap_pct = feats.get("opening_gap_pct")
    if pdc is None or day_open is None or gap_pct is None:
        return None
    return float(pdc), float(day_open), float(gap_pct)


def detect_gap_up_reversal(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    g = _gap_context(ctx["features"])
    if g is None:
        return None
    pdc, day_open, gap_pct = g
    min_gap = float(params.get("min_gap_pct", 0.20))
    bar = ctx["bar"]
    if gap_pct >= min_gap and bar.close < day_open and bar.close < bar.open:
        return {
            "direction": "BEARISH",
            "status": "PENDING_CONFIRMATION",
            "reference_level": day_open,
            "confirmation_level": bar.low,
            "invalidation_level": max(bar.high, day_open),
            "evidence": [f"gap_up={gap_pct:.2f}% >= {min_gap}%, close={bar.close:.2f} < day_open={day_open:.2f}"],
        }
    return None


def detect_gap_down_reversal(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    g = _gap_context(ctx["features"])
    if g is None:
        return None
    pdc, day_open, gap_pct = g
    min_gap = float(params.get("min_gap_pct", 0.20))
    bar = ctx["bar"]
    if gap_pct <= -min_gap and bar.close > day_open and bar.close > bar.open:
        return {
            "direction": "BULLISH",
            "status": "PENDING_CONFIRMATION",
            "reference_level": day_open,
            "confirmation_level": bar.high,
            "invalidation_level": min(bar.low, day_open),
            "evidence": [f"gap_down={gap_pct:.2f}% <= -{min_gap}%, close={bar.close:.2f} > day_open={day_open:.2f}"],
        }
    return None


def detect_gap_fill(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    if ctx.get("gap_fill_done"):
        return None
    g = _gap_context(ctx["features"])
    if g is None:
        return None
    pdc, day_open, gap_pct = g
    min_gap = float(params.get("min_gap_pct", 0.20))
    bar = ctx["bar"]
    if gap_pct >= min_gap and bar.low <= pdc:
        return {
            "direction": "BEARISH",
            "status": "CONFIRMED",
            "reference_level": pdc,
            "confirmation_level": pdc,
            "invalidation_level": day_open,
            "evidence": [f"gap_up={gap_pct:.2f}% filled at pdc={pdc:.2f}"],
        }
    if gap_pct <= -min_gap and bar.high >= pdc:
        return {
            "direction": "BULLISH",
            "status": "CONFIRMED",
            "reference_level": pdc,
            "confirmation_level": pdc,
            "invalidation_level": day_open,
            "evidence": [f"gap_down={gap_pct:.2f}% filled at pdc={pdc:.2f}"],
        }
    return None


def detect_pdc_rejection(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    feats = ctx["features"]
    if not feats or feats.get("pdc") is None:
        return None
    pdc = float(feats["pdc"])
    atr = float(feats["atr_14"]) if feats.get("atr_14") else 1.0
    prox = atr * float(params.get("level_proximity_atr", 0.25))
    bar = ctx["bar"]

    if bar.low <= pdc + prox and bar.close > pdc and bar.close > bar.open:
        return {
            "direction": "BULLISH",
            "status": "CONFIRMED",
            "reference_level": pdc,
            "confirmation_level": pdc,
            "invalidation_level": pdc - prox,
            "evidence": [f"pdc_bullish_rejection at {pdc:.2f}, close={bar.close:.2f}"],
        }
    if bar.high >= pdc - prox and bar.close < pdc and bar.close < bar.open:
        return {
            "direction": "BEARISH",
            "status": "CONFIRMED",
            "reference_level": pdc,
            "confirmation_level": pdc,
            "invalidation_level": pdc + prox,
            "evidence": [f"pdc_bearish_rejection at {pdc:.2f}, close={bar.close:.2f}"],
        }
    return None


SETUP_REGISTRY.register(
    SetupDefinition("GAP_UP_REVERSAL", "GAP", "Gap up fails below session open", "ANY", ("pdc", "day_open", "opening_gap_pct"), "1.0.0", "Opening gap up followed by bearish rejection below day open."),
    detect_gap_up_reversal,
)
SETUP_REGISTRY.register(
    SetupDefinition("GAP_DOWN_REVERSAL", "GAP", "Gap down recovers above session open", "ANY", ("pdc", "day_open", "opening_gap_pct"), "1.0.0", "Opening gap down followed by bullish rejection above day open."),
    detect_gap_down_reversal,
)
SETUP_REGISTRY.register(
    SetupDefinition("GAP_FILL", "GAP", "Opening gap completes fill back to previous day close", "ANY", ("pdc", "day_open", "opening_gap_pct"), "1.0.0", "Full gap fill reaching previous session close."),
    detect_gap_fill,
)
SETUP_REGISTRY.register(
    SetupDefinition("PDC_REJECTION", "GAP", "Price tests and rejects Previous Day Close", "ANY", ("pdc", "atr_14"), "1.0.0", "Rejection off previously completed session close."),
    detect_pdc_rejection,
)
