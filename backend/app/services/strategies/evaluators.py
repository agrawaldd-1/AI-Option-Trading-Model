from typing import Any

from app.services.strategies.base import DirectionalBias
from app.services.strategies.registry import STRATEGY_REGISTRY
from app.services.strategies.schemas import StrategyCandidate, StrategyDefinition


def _check_htf_alignment(
    direction: DirectionalBias,
    daily_trend: DirectionalBias,
    htf_bias: DirectionalBias,
    require_htf: bool,
) -> tuple[bool, list[str]]:
    if direction not in ("BULLISH", "BEARISH"):
        return False, ["non_directional_setup"]
    if not require_htf:
        return True, []
    conflicts: list[str] = []
    if daily_trend in ("BULLISH", "BEARISH") and daily_trend != direction:
        conflicts.append(f"daily_trend={daily_trend}_opposes_{direction}")
    if htf_bias in ("BULLISH", "BEARISH") and htf_bias != direction:
        conflicts.append(f"1h_bias={htf_bias}_opposes_{direction}")
    return len(conflicts) == 0, conflicts


def _evaluate_setup_based_strategy(
    strategy_name: str,
    ctx: dict[str, Any],
    rule: dict[str, Any],
) -> StrategyCandidate | None:
    setups: list[dict[str, Any]] = ctx.get("active_setups") or []
    target_types = set(rule.get("setup_types") or [])
    min_q = float(rule.get("min_setup_quality", 0.4))
    daily_trend: DirectionalBias = ctx.get("daily_trend", "UNCERTAIN")
    htf_bias: DirectionalBias = ctx.get("htf_bias", "UNCERTAIN")
    req_htf = bool(rule.get("require_htf_alignment", True))

    matching = [
        s
        for s in setups
        if s.get("setup_type") in target_types
        and s.get("status") == "CONFIRMED"
        and s.get("direction") in ("BULLISH", "BEARISH")
        and (s.get("quality_score") or 0.0) >= min_q
    ]
    if not matching:
        return None

    best = max(matching, key=lambda s: float(s.get("quality_score") or 0.0))
    direction: DirectionalBias = best["direction"]
    aligned, conflicts = _check_htf_alignment(direction, daily_trend, htf_bias, req_htf)
    if not aligned:
        return None

    return StrategyCandidate(
        strategy_name=strategy_name,
        direction=direction,
        decision="BUY_CE" if direction == "BULLISH" else "BUY_PE",
        source_setup_type=best["setup_type"],
        quality_score=float(best.get("quality_score") or 0.5),
        supporting_evidence=[
            f"setup={best['setup_type']}({direction})",
            f"setup_quality={best.get('quality_score')}",
            f"daily={daily_trend}",
            f"1h={htf_bias}",
        ],
        conflicting_evidence=conflicts,
    )


def _evaluate_chart_pattern_strategy(ctx: dict[str, Any], rule: dict[str, Any]) -> StrategyCandidate | None:
    chart_pats: list[dict[str, Any]] = ctx.get("active_chart_patterns") or []
    min_q = float(rule.get("min_setup_quality", 0.5))
    daily_trend: DirectionalBias = ctx.get("daily_trend", "UNCERTAIN")
    htf_bias: DirectionalBias = ctx.get("htf_bias", "UNCERTAIN")
    req_htf = bool(rule.get("require_htf_alignment", True))

    matching = [
        p
        for p in chart_pats
        if p.get("status") == "CONFIRMED"
        and p.get("breakout_direction") in ("BULLISH", "BEARISH")
        and (p.get("geometry_score") or 0.0) >= min_q
    ]
    if not matching:
        return None

    best = max(matching, key=lambda p: float(p.get("geometry_score") or 0.0))
    direction: DirectionalBias = best["breakout_direction"]
    aligned, conflicts = _check_htf_alignment(direction, daily_trend, htf_bias, req_htf)
    if not aligned:
        return None

    return StrategyCandidate(
        strategy_name="CHART_PATTERN_BREAKOUT",
        direction=direction,
        decision="BUY_CE" if direction == "BULLISH" else "BUY_PE",
        source_pattern_type=best["pattern_type"],
        quality_score=float(best.get("geometry_score") or 0.5),
        supporting_evidence=[
            f"chart_pattern={best['pattern_type']}({direction})",
            f"geometry_score={best.get('geometry_score')}",
            f"daily={daily_trend}",
            f"1h={htf_bias}",
        ],
        conflicting_evidence=conflicts,
    )


def _make_setup_fn(name: str):
    def _fn(ctx: dict[str, Any], rule: dict[str, Any]) -> StrategyCandidate | None:
        return _evaluate_setup_based_strategy(name, ctx, rule)
    return _fn


_SETUP_STRATEGY_META = [
    ("OPENING_RANGE_BREAKOUT", "BREAKOUT", "Opening Range Breakout aligned with HTF bias and 5M confirmation"),
    ("PDH_PDL_BREAKOUT", "BREAKOUT", "Previous Day High/Low breakout aligned with HTF bias"),
    ("BREAKOUT_RETEST", "CONTINUATION", "Confirmed breakout retest continuation"),
    ("TREND_PULLBACK", "TREND", "Trend pullback continuation in direction of HTF trend"),
    ("FALSE_BREAKOUT_REVERSAL", "REVERSAL", "False breakout liquidity trap reversal"),
    ("GAP_FADE_OR_CONTINUATION", "GAP", "Gap fill / Gap-and-Go intraday setup"),
    ("CPR_PIVOT_REACTION", "MEAN_REVERSION", "CPR / Pivot level reaction setup"),
    ("RANGE_BREAKOUT", "BREAKOUT", "Consolidation range breakout & liquidity sweep reversal"),
]

for _name, _cat, _desc in _SETUP_STRATEGY_META:
    STRATEGY_REGISTRY.register(StrategyDefinition(_name, _cat, _desc), _make_setup_fn(_name))

STRATEGY_REGISTRY.register(
    StrategyDefinition("CHART_PATTERN_BREAKOUT", "PATTERN", "Confirmed Phase 7.1 chart pattern breakout"),
    _evaluate_chart_pattern_strategy,
)
