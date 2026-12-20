from app.services.strategies.base import SignalDecision
from app.services.strategies.schemas import StrategyCandidate


def resolve_strategy_conflicts(
    candidates: list[StrategyCandidate],
) -> tuple[SignalDecision, StrategyCandidate | None, list[str]]:
    """
    Deterministic conflict resolution:
    - Empty candidates -> NO_TRADE
    - Simultaneous opposing BULLISH and BEARISH candidates -> NO_TRADE
    - Same-direction agreement -> highest quality candidate wins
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
                f"CONFLICTING_BULLISH_AND_BEARISH_STRATEGIES:bull={[c.strategy_name for c in bulls]},bear={[c.strategy_name for c in bears]}"
            ],
        )

    best = max(candidates, key=lambda c: (c.quality_score, c.strategy_name))
    return best.decision, best, []
