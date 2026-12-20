from typing import Any

from app.services.strategies.base import DirectionalBias
from app.services.strategies.registry import STRATEGY_REGISTRY
from app.services.strategies.schemas import StrategyCandidate, StrategyDefinition


def _check_htf_alignment(
    direction: DirectionalBias,
    daily_trend: DirectionalBias,
    htf_bias: DirectionalBias,
    require_htf: bool,
    allow_countertrend_neutral_htf: bool = False,
) -> tuple[bool, list[str]]:
    if direction not in ("BULLISH", "BEARISH"):
        return False, ["non_directional_setup"]
    if daily_trend == "UNCERTAIN" or htf_bias == "UNCERTAIN":
        return False, ["htf_context_uncertain"]

    if require_htf:
        conflicts: list[str] = []
        if daily_trend != direction:
            conflicts.append(f"daily_trend={daily_trend}_requires_{direction}")
        if htf_bias != direction:
            conflicts.append(f"1h_bias={htf_bias}_requires_{direction}")
        return len(conflicts) == 0, conflicts

    # Countertrend / mean-reversion rule: allow NEUTRAL or opposing HTF only if explicitly configured
    if not allow_countertrend_neutral_htf and (daily_trend != direction or htf_bias != direction):
        return False, ["countertrend_neutral_htf_disallowed"]
    notes: list[str] = []
    if daily_trend != direction:
        notes.append(f"countertrend_vs_daily={daily_trend}")
    if htf_bias != direction:
        notes.append(f"countertrend_vs_1h={htf_bias}")
    return True, notes


def _score_research_eligibility(
    *,
    base_score: float,
    daily_trend: DirectionalBias,
    htf_bias: DirectionalBias,
    direction: DirectionalBias,
    vol_regime: str,
) -> float:
    """Deterministic research eligibility score (not a calibrated probability)."""
    score = max(0.0, min(1.0, float(base_score)))
    if daily_trend == direction:
        score += 0.10
    if htf_bias == direction:
        score += 0.10
    if vol_regime in ("NORMAL_VOLATILITY", "LOW_VOLATILITY"):
        score += 0.05
    return round(min(1.0, score), 4)


def _evaluate_setup_based_strategy(
    strategy_name: str,
    ctx: dict[str, Any],
    rule: dict[str, Any],
) -> list[StrategyCandidate]:
    if rule.get("requires_vwap") and not ctx.get("has_genuine_volume", False):
        return []

    setups: list[dict[str, Any]] = ctx.get("active_setups") or []
    target_types = set(rule.get("setup_types") or [])
    min_q = float(rule.get("min_setup_quality", 0.4))
    daily_trend: DirectionalBias = ctx.get("daily_trend", "UNCERTAIN")
    htf_bias: DirectionalBias = ctx.get("htf_bias", "UNCERTAIN")
    req_htf = bool(rule.get("require_htf_alignment", True))
    allow_ct = bool(rule.get("allow_countertrend_neutral_htf", False))
    vol_regime = (ctx.get("market_context") or {}).get("volatility_regime", "UNCERTAIN")
    priority = int(rule.get("priority", 5))
    as_of = ctx.get("as_of")

    candidates: list[StrategyCandidate] = []
    for direction in ("BULLISH", "BEARISH"):
        matching = [
            s
            for s in setups
            if s.get("setup_type") in target_types
            and s.get("status") == "CONFIRMED"
            and s.get("direction") == direction
            and (s.get("quality_score") or 0.0) >= min_q
            and (as_of is None or (
                (s.get("available_at") is None or s["available_at"] <= as_of)
                and (s.get("confirmed_at") is None or s["confirmed_at"] <= as_of)
            ))
        ]
        if not matching:
            continue

        aligned, conflicts = _check_htf_alignment(direction, daily_trend, htf_bias, req_htf, allow_ct)
        if not aligned:
            continue

        best = max(matching, key=lambda s: (float(s.get("quality_score") or 0.0), int(s.get("id") or 0)))
        setup_id = best.get("id")
        confirmed_at = best.get("confirmed_at")
        ep_key = (
            f"setup:{setup_id}"
            if setup_id is not None
            else f"setup:{best['setup_type']}:{direction}:{confirmed_at.isoformat() if confirmed_at else 'na'}"
        )
        elig_score = _score_research_eligibility(
            base_score=float(best.get("quality_score") or 0.5),
            daily_trend=daily_trend,
            htf_bias=htf_bias,
            direction=direction,
            vol_regime=vol_regime,
        )
        candidates.append(
            StrategyCandidate(
                strategy_name=strategy_name,
                direction=direction,
                decision="BUY_CE" if direction == "BULLISH" else "BUY_PE",
                source_setup_type=best["setup_type"],
                source_episode_key=ep_key,
                consumed_episode_keys=[ep_key],
                source_setup_ids=[int(setup_id)] if setup_id is not None else [],
                source_timeframe=best.get("timeframe") or "15m",
                source_confirmed_at=confirmed_at,
                invalidation_level=best.get("invalidation_level"),
                priority=priority,
                quality_score=elig_score,
                contributing_strategies=[strategy_name],
                supporting_evidence=[
                    f"setup={best['setup_type']}({direction})",
                    f"episode={ep_key}",
                    f"eligibility_score={elig_score}",
                    f"daily={daily_trend}",
                    f"1h={htf_bias}",
                ],
                conflicting_evidence=conflicts,
            )
        )
    return candidates


def _evaluate_chart_pattern_strategy(ctx: dict[str, Any], rule: dict[str, Any]) -> list[StrategyCandidate]:
    if rule.get("requires_vwap") and not ctx.get("has_genuine_volume", False):
        return []

    chart_pats: list[dict[str, Any]] = ctx.get("active_chart_patterns") or []
    min_q = float(rule.get("min_setup_quality", 0.5))
    daily_trend: DirectionalBias = ctx.get("daily_trend", "UNCERTAIN")
    htf_bias: DirectionalBias = ctx.get("htf_bias", "UNCERTAIN")
    req_htf = bool(rule.get("require_htf_alignment", True))
    allow_ct = bool(rule.get("allow_countertrend_neutral_htf", False))
    vol_regime = (ctx.get("market_context") or {}).get("volatility_regime", "UNCERTAIN")
    priority = int(rule.get("priority", 5))

    candidates: list[StrategyCandidate] = []
    for direction in ("BULLISH", "BEARISH"):
        matching = [
            p
            for p in chart_pats
            if p.get("status") == "CONFIRMED"
            and p.get("breakout_direction") == direction
            and (p.get("geometry_score") or 0.0) >= min_q
        ]
        if not matching:
            continue

        aligned, conflicts = _check_htf_alignment(direction, daily_trend, htf_bias, req_htf, allow_ct)
        if not aligned:
            continue

        best = max(matching, key=lambda p: (float(p.get("geometry_score") or 0.0), str(p.get("pattern_uid") or "")))
        pat_uid = best.get("pattern_uid")
        confirmed_at = best.get("confirmed_at")
        ep_key = (
            f"chart:{pat_uid}"
            if pat_uid
            else f"chart:{best['pattern_type']}:{direction}:{confirmed_at.isoformat() if confirmed_at else 'na'}"
        )
        elig_score = _score_research_eligibility(
            base_score=float(best.get("geometry_score") or 0.5),
            daily_trend=daily_trend,
            htf_bias=htf_bias,
            direction=direction,
            vol_regime=vol_regime,
        )
        candidates.append(
            StrategyCandidate(
                strategy_name="CHART_PATTERN_BREAKOUT",
                direction=direction,
                decision="BUY_CE" if direction == "BULLISH" else "BUY_PE",
                source_pattern_type=best["pattern_type"],
                source_episode_key=ep_key,
                consumed_episode_keys=[ep_key],
                source_pattern_uids=[str(pat_uid)] if pat_uid else [],
                source_timeframe=best.get("timeframe") or "15m",
                source_confirmed_at=confirmed_at,
                invalidation_level=best.get("invalidation_level"),
                priority=priority,
                quality_score=elig_score,
                contributing_strategies=["CHART_PATTERN_BREAKOUT"],
                supporting_evidence=[
                    f"chart_pattern={best['pattern_type']}({direction})",
                    f"episode={ep_key}",
                    f"eligibility_score={elig_score}",
                    f"daily={daily_trend}",
                    f"1h={htf_bias}",
                ],
                conflicting_evidence=conflicts,
            )
        )
    return candidates


def _make_setup_fn(name: str):
    def _fn(ctx: dict[str, Any], rule: dict[str, Any]) -> list[StrategyCandidate]:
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
