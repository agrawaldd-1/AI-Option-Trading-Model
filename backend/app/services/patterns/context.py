from typing import Any

from app.services.patterns.base import ContextStatus, PatternDirection


def evaluate_pattern_context(
    direction: PatternDirection,
    pattern_high: float,
    pattern_low: float,
    base_features: dict[str, Any] | None,
    htf_1h_features: dict[str, Any] | None = None,
    htf_1d_features: dict[str, Any] | None = None,
    vix_features: dict[str, Any] | None = None,
) -> tuple[ContextStatus, list[str]]:
    """
    Evaluate market context using strictly point-in-time Phase 4 v1.0.1 features.
    Returns (context_status, context_evidence).
    """
    if not base_features:
        return "UNAVAILABLE", ["context=UNAVAILABLE (Phase 4 features missing)"]

    evidence: list[str] = []
    score = 0

    ribbon_1h = (htf_1h_features or {}).get("ema_ribbon_alignment")
    ribbon_1d = (htf_1d_features or {}).get("ema_ribbon_alignment")
    rsi = base_features.get("rsi_14")
    adx = base_features.get("adx_14")
    sup = base_features.get("nearest_support")
    res = base_features.get("nearest_resistance")
    pdl = base_features.get("pdl")
    pdh = base_features.get("pdh")

    if direction == "NEUTRAL":
        if adx is not None and float(adx) < 20.0:
            evidence.append(f"adx_14={float(adx):.1f} < 20 (range/indecision context)")
            return "SUPPORTIVE", evidence
        return "NEUTRAL", ["neutral_pattern_context"]

    if direction == "BULLISH":
        if ribbon_1h == "BULLISH":
            score += 1
            evidence.append("1h_ribbon=BULLISH")
        elif ribbon_1h == "BEARISH":
            score -= 1
            evidence.append("1h_ribbon=BEARISH (conflicting)")

        if ribbon_1d == "BULLISH":
            score += 1
            evidence.append("1d_ribbon=BULLISH")

        if rsi is not None and float(rsi) <= 40.0:
            score += 1
            evidence.append(f"rsi_14={float(rsi):.1f} (oversold/pullback)")
        elif rsi is not None and float(rsi) >= 75.0:
            score -= 1
            evidence.append(f"rsi_14={float(rsi):.1f} (overbought)")

        # Proximity to support / PDL
        for lvl_name, lvl_val in (("nearest_support", sup), ("pdl", pdl)):
            if lvl_val is not None and pattern_low > 0:
                dist = abs(pattern_low - float(lvl_val)) / pattern_low
                if dist <= 0.003:
                    score += 1
                    evidence.append(f"near_{lvl_name}={float(lvl_val):.2f}")
                    break

    elif direction == "BEARISH":
        if ribbon_1h == "BEARISH":
            score += 1
            evidence.append("1h_ribbon=BEARISH")
        elif ribbon_1h == "BULLISH":
            score -= 1
            evidence.append("1h_ribbon=BULLISH (conflicting)")

        if ribbon_1d == "BEARISH":
            score += 1
            evidence.append("1d_ribbon=BEARISH")

        if rsi is not None and float(rsi) >= 60.0:
            score += 1
            evidence.append(f"rsi_14={float(rsi):.1f} (overbought/rally)")
        elif rsi is not None and float(rsi) <= 25.0:
            score -= 1
            evidence.append(f"rsi_14={float(rsi):.1f} (oversold)")

        for lvl_name, lvl_val in (("nearest_resistance", res), ("pdh", pdh)):
            if lvl_val is not None and pattern_high > 0:
                dist = abs(pattern_high - float(lvl_val)) / pattern_high
                if dist <= 0.003:
                    score += 1
                    evidence.append(f"near_{lvl_name}={float(lvl_val):.2f}")
                    break

    if vix_features and vix_features.get("ema_ribbon_alignment"):
        evidence.append(f"vix_ribbon={vix_features['ema_ribbon_alignment']}")

    if score >= 1:
        return "SUPPORTIVE", evidence
    if score <= -1:
        return "CONFLICTING", evidence
    return "NEUTRAL", evidence or ["context=NEUTRAL"]
