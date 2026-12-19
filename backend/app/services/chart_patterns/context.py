from typing import Any

from app.services.chart_patterns.base import ChartPatternDirection


def evaluate_chart_context(
    direction_hypothesis: ChartPatternDirection,
    base_features: dict[str, Any] | None,
    htf_features: dict[str, Any] | None = None,
    vix_features: dict[str, Any] | None = None,
    structure_state: str = "UNCERTAIN",
    recent_patterns: list[Any] | None = None,
) -> tuple[list[str], list[str], str]:
    """
    Collect supporting and conflicting contextual evidence from Phase 4/5/6.
    Never uses context to bypass invalid geometry; volume_confirmation_status is UNAVAILABLE for zero-volume spot.
    """
    evidence: list[str] = []
    conflicting: list[str] = []

    if not base_features:
        conflicting.append("phase4_features_unavailable_or_stale")
        return evidence, conflicting, "UNAVAILABLE"

    ribbon = base_features.get("ema_ribbon_alignment")
    rsi = base_features.get("rsi_14")
    adx = base_features.get("adx_14")
    htf_ribbon = (htf_features or {}).get("ema_ribbon_alignment")

    if ribbon:
        if direction_hypothesis == "BULLISH":
            (evidence if ribbon == "BULLISH" else conflicting).append(f"ema_ribbon={ribbon}")
        elif direction_hypothesis == "BEARISH":
            (evidence if ribbon == "BEARISH" else conflicting).append(f"ema_ribbon={ribbon}")
        else:
            evidence.append(f"ema_ribbon={ribbon}")

    if htf_ribbon:
        if direction_hypothesis in ("BULLISH", "BEARISH") and htf_ribbon != direction_hypothesis and htf_ribbon != "NEUTRAL":
            conflicting.append(f"htf_ribbon={htf_ribbon}")
        else:
            evidence.append(f"htf_ribbon={htf_ribbon}")

    if rsi is not None:
        evidence.append(f"rsi_14={float(rsi):.1f}")
    if adx is not None:
        evidence.append(f"adx_14={float(adx):.1f}")
    if structure_state != "UNCERTAIN":
        evidence.append(f"structure_state={structure_state}")
    if vix_features and vix_features.get("close") is not None:
        evidence.append(f"india_vix={float(vix_features['close']):.2f}")
    if recent_patterns:
        evidence.append(f"candlestick_evidence={[p.pattern_name for p in recent_patterns[-3:]]}")

    return evidence, conflicting, "UNAVAILABLE"
