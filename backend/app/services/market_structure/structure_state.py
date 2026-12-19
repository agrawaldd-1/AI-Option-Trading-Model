from app.services.market_structure.base import StructureEventRecord, StructureState, SwingPointRecord
from app.services.market_structure.configuration import SwingsConfig


def _equal_tolerance(ref_price: float, atr: float | None, cfg: SwingsConfig) -> float:
    pct_tol = abs(ref_price) * cfg.equal_tolerance_pct
    atr_tol = (atr * cfg.equal_tolerance_atr) if (atr and atr > 0) else 0.0
    return max(pct_tol, atr_tol)


def classify_swing_label(
    new_swing: SwingPointRecord,
    prev_same_type: SwingPointRecord | None,
    atr: float | None,
    cfg: SwingsConfig,
    prior_state: StructureState,
) -> tuple[str | None, StructureEventRecord | None]:
    """Classify a newly confirmed swing as HH/LH/EQH or HL/LL/EQL."""
    if prev_same_type is None:
        return None, None

    tol = _equal_tolerance(prev_same_type.price, atr, cfg)
    diff = new_swing.price - prev_same_type.price

    if new_swing.swing_type == "SWING_HIGH":
        if abs(diff) <= tol:
            label = "EQH"
            direction = "NEUTRAL"
        elif diff > tol:
            label = "HH"
            direction = "BULLISH"
        else:
            label = "LH"
            direction = "BEARISH"
    else:
        if abs(diff) <= tol:
            label = "EQL"
            direction = "NEUTRAL"
        elif diff > tol:
            label = "HL"
            direction = "BULLISH"
        else:
            label = "LL"
            direction = "BEARISH"

    new_swing.structure_label = label
    ev = StructureEventRecord(
        uid=f"{label}:{new_swing.uid}",
        event_type=label,
        direction=direction,  # type: ignore[arg-type]
        origin_timestamp=new_swing.pivot_timestamp,
        detected_at=new_swing.confirmation_timestamp,
        confirmed_at=new_swing.confirmation_timestamp,
        available_at=new_swing.available_at,
        reference_level=prev_same_type.price,
        break_price=new_swing.price,
        reference_swing_uid=prev_same_type.uid,
        prior_structure=prior_state,
        resulting_structure=prior_state,
        evidence=[f"{label}: new={new_swing.price:.2f} vs prev={prev_same_type.price:.2f} (tol={tol:.2f})"],
    )
    return label, ev


def derive_structure_state(
    recent_high_labels: list[str],
    recent_low_labels: list[str],
    current_state: StructureState,
) -> StructureState:
    """
    Determine market structure state without forcing a direction on insufficient swings.
    Returns BULLISH, BEARISH, SIDEWAYS, TRANSITIONING, or UNCERTAIN.
    """
    if not recent_high_labels or not recent_low_labels:
        return "UNCERTAIN"

    lh = recent_high_labels[-1]
    ll = recent_low_labels[-1]

    if lh == "HH" and ll == "HL":
        return "BULLISH"
    if lh == "LH" and ll == "LL":
        return "BEARISH"
    if lh in ("EQH",) and ll in ("EQL",):
        return "SIDEWAYS"
    if (lh == "HH" and ll == "LL") or (lh == "LH" and ll == "HL"):
        return "SIDEWAYS" if current_state == "SIDEWAYS" else "TRANSITIONING"
    if lh in ("EQH", "HH") and ll == "HL":
        return "BULLISH" if current_state == "BULLISH" else "TRANSITIONING"
    if lh == "LH" and ll in ("EQL", "LL"):
        return "BEARISH" if current_state == "BEARISH" else "TRANSITIONING"
    return "UNCERTAIN"
