from typing import Any

from app.services.intraday_setups.base import SetupDefinition
from app.services.intraday_setups.registry import SETUP_REGISTRY


def _check_vwap_available(ctx: dict[str, Any]) -> tuple[float | None, list[str]]:
    bar = ctx["bar"]
    feats = ctx["features"] or {}
    vwap_cfg = ctx.get("vwap_cfg")
    req_vol = getattr(vwap_cfg, "require_genuine_volume", True) if vwap_cfg is not None else True

    reasons: list[str] = []
    if req_vol and bar.volume <= 0:
        reasons.append("genuine_volume_unavailable (bar.volume <= 0)")
    vwap_val = feats.get("vwap")
    if vwap_val is None:
        reasons.append("session_vwap_unavailable")
    if reasons:
        return None, reasons
    return float(vwap_val), []


def detect_vwap_bounce(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    vwap, reasons = _check_vwap_available(ctx)
    if vwap is None:
        return {
            "direction": "NEUTRAL",
            "status": "UNAVAILABLE",
            "reference_level": None,
            "confirmation_level": None,
            "invalidation_level": None,
            "unavailable_reasons": reasons,
            "evidence": reasons,
        }
    bar = ctx["bar"]
    feats = ctx["features"] or {}
    atr = float(feats["atr_14"]) if feats.get("atr_14") else max(bar.high - bar.low, 1.0)
    prox = atr * float(params.get("vwap_proximity_atr", 0.25))

    if bar.low <= vwap + prox and bar.close > vwap and bar.close > bar.open:
        return {
            "direction": "BULLISH",
            "status": "CONFIRMED",
            "reference_level": vwap,
            "confirmation_level": vwap,
            "invalidation_level": vwap - prox,
            "evidence": [f"vwap_bounce: low={bar.low:.2f} tested vwap={vwap:.2f}, close={bar.close:.2f}"],
        }
    return None


def detect_vwap_rejection(ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any] | None:
    vwap, reasons = _check_vwap_available(ctx)
    if vwap is None:
        return {
            "direction": "NEUTRAL",
            "status": "UNAVAILABLE",
            "reference_level": None,
            "confirmation_level": None,
            "invalidation_level": None,
            "unavailable_reasons": reasons,
            "evidence": reasons,
        }
    bar = ctx["bar"]
    feats = ctx["features"] or {}
    atr = float(feats["atr_14"]) if feats.get("atr_14") else max(bar.high - bar.low, 1.0)
    prox = atr * float(params.get("vwap_proximity_atr", 0.25))

    if bar.high >= vwap - prox and bar.close < vwap and bar.close < bar.open:
        return {
            "direction": "BEARISH",
            "status": "CONFIRMED",
            "reference_level": vwap,
            "confirmation_level": vwap,
            "invalidation_level": vwap + prox,
            "evidence": [f"vwap_rejection: high={bar.high:.2f} tested vwap={vwap:.2f}, close={bar.close:.2f}"],
        }
    return None


SETUP_REGISTRY.register(
    SetupDefinition(
        setup_name="VWAP_BOUNCE",
        setup_group="VWAP",
        directional_hypothesis="Price tests genuine session VWAP from above and rejects upward",
        required_regime="BULLISH_OR_RANGE",
        required_data=("vwap", "genuine_volume", "atr_14"),
        version="1.0.0",
        description="Requires genuine traded volume and session VWAP; returns UNAVAILABLE on index spot.",
    ),
    detect_vwap_bounce,
)
SETUP_REGISTRY.register(
    SetupDefinition(
        setup_name="VWAP_REJECTION",
        setup_group="VWAP",
        directional_hypothesis="Price tests genuine session VWAP from below and rejects downward",
        required_regime="BEARISH_OR_RANGE",
        required_data=("vwap", "genuine_volume", "atr_14"),
        version="1.0.0",
        description="Requires genuine traded volume and session VWAP; returns UNAVAILABLE on index spot.",
    ),
    detect_vwap_rejection,
)
