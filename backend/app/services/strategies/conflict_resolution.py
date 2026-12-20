from app.services.strategies.base import SignalDecision
from app.services.strategies.schemas import StrategyCandidate


def resolve_strategy_conflicts(
    candidates: list[StrategyCandidate],
) -> tuple[SignalDecision, StrategyCandidate | None, list[str]]:
    """
    Deterministic Phase 10.1 conflict resolution:
    - Empty candidates -> NO_TRADE
    - Simultaneous opposing BULLISH and BEARISH candidates -> NO_TRADE
    - Same-direction agreement -> groups contributing strategies and selects highest priority/quality candidate
    """
    if not candidates:
        return "NO_TRADE", None, ["NO_ELIGIBLE_STRATEGY_CANDIDATE"]

    bulls = [c for c in candidates if c.direction == "BULLISH"]
    bears = [c for c in candidates if c.direction == "BEARISH"]

    if bulls and bears:
        return (
            "NO_TRADE",
            None,
            [
                f"CONFLICTING_BULLISH_AND_BEARISH_CANDIDATES:bull={sorted({c.strategy_name for c in bulls})},bear={sorted({c.strategy_name for c in bears})}"
            ],
        )

    best = min(candidates, key=lambda c: (c.priority, -c.quality_score, c.strategy_name))
    contributing = sorted({s for c in candidates for s in (c.contributing_strategies or [c.strategy_name])})
    best.contributing_strategies = contributing
    if len(contributing) > 1:
        best.supporting_evidence.append(f"grouped_strategies={','.join(contributing)}")
    return best.decision, best, []
