import hashlib
from datetime import datetime
from typing import Any, Callable, Sequence

import app.services.strategies.evaluators  # noqa: F401
from app.services.patterns.geometry import IST, CandleBar
from app.services.strategies.configuration import StrategiesConfig
from app.services.strategies.conflict_resolution import resolve_strategy_conflicts
from app.services.strategies.data_quality_filters import check_mandatory_quality_gates
from app.services.strategies.entry_confirmation import check_5m_entry_confirmation
from app.services.strategies.lifecycle import parse_ist_cutoff, update_signal_lifecycle
from app.services.strategies.multi_timeframe_trend import evaluate_timeframe_bias
from app.services.strategies.registry import STRATEGY_REGISTRY
from app.services.strategies.schemas import DecisionLedgerRecord, ResearchSignalRecord, StrategyCandidate

LookupDictFn = Callable[[datetime], dict[str, Any] | None]
LookupListFn = Callable[[datetime], list[dict[str, Any]]]
LookupStrFn = Callable[[datetime], str]


def scan_strategy_signals(
    *,
    bars_5m: Sequence[CandleBar],
    config: StrategiesConfig,
    daily_features_fn: LookupDictFn | None = None,
    htf_features_fn: LookupDictFn | None = None,
    features_5m_fn: LookupDictFn | None = None,
    daily_structure_fn: LookupStrFn | None = None,
    htf_structure_fn: LookupStrFn | None = None,
    setups_fn: LookupListFn | None = None,
    chart_patterns_fn: LookupListFn | None = None,
    candlestick_5m_fn: LookupListFn | None = None,
    market_context_fn: LookupDictFn | None = None,
    derivatives_context_fn: LookupDictFn | None = None,
    research_profile: str = "SPOT_RESEARCH_BASELINE",
    source_dataset_identities: dict[str, Any] | None = None,
    dataset_version: str = "v1",
    cancel_check: Callable[[], bool] | None = None,
    record_no_trade_on_bars: bool = False,
    ledger_out: list[DecisionLedgerRecord] | None = None,
) -> tuple[list[ResearchSignalRecord], list[dict[str, Any]]]:
    """
    Chronological, strictly causal Phase 10.1 Rule-Based Strategy Engine.
    - Deduplicates by source_episode_key so one unchanged setup emits at most 1 candidate.
    - Blocks new intraday signals at or after configured strict_intraday_expiry_ist.
    - Enforces mandatory HTF, 5M, and freshness gates.
    - Evaluates bullish and bearish candidates separately before conflict resolution.
    - Records exactly one DecisionLedgerRecord per evaluated 5M bar when ledger_out is provided.
    """
    if not bars_5m:
        return [], []

    cfg_hash = config.config_hash
    expiry_cutoff = parse_ist_cutoff(config.session_policy.strict_intraday_expiry_ist)
    enabled_rules = [
        (name, rule, rule.model_dump(), STRATEGY_REGISTRY.get_evaluator(name))
        for name, rule in config.strategies.items()
        if rule.enabled
    ]

    active_signals: list[ResearchSignalRecord] = []
    all_signals: list[ResearchSignalRecord] = []
    all_events: list[dict[str, Any]] = []
    seen_uids: set[str] = set()
    consumed_episodes: set[str] = set()
    last_signal_bar_by_dir: dict[str, int] = {}

    def _record_ledger(
        bar_obj: CandleBar,
        as_of_ts: datetime,
        decision: str,
        strategy_name: str,
        ep_key: str | None,
        reasons: list[str],
        d_trend: str,
        h_bias: str,
        v_reg: str,
    ) -> None:
        if ledger_out is not None:
            ledger_out.append(
                DecisionLedgerRecord(
                    decision_timestamp=bar_obj.timestamp,
                    available_at=as_of_ts,
                    research_profile=research_profile,
                    decision=decision,  # type: ignore[arg-type]
                    strategy_name=strategy_name,
                    source_episode_key=ep_key,
                    rejection_reasons=reasons[:10],
                    daily_trend=d_trend,  # type: ignore[arg-type]
                    htf_bias=h_bias,  # type: ignore[arg-type]
                    volatility_regime=v_reg,
                )
            )

    for i, bar in enumerate(bars_5m):
        if cancel_check is not None and i % 500 == 0 and cancel_check():
            raise RuntimeError("Strategy replay cancelled.")

        as_of = bar.candle_close_time

        # 1. Update active signal lifecycles
        still_active: list[ResearchSignalRecord] = []
        for sig in active_signals:
            ev = update_signal_lifecycle(
                sig,
                bar,
                i,
                strict_intraday_expiry_ist=config.session_policy.strict_intraday_expiry_ist,
            )
            if ev is not None:
                all_events.append(ev)
            if sig.lifecycle_status in ("GENERATED", "ACTIVE"):
                still_active.append(sig)
        active_signals = still_active

        # 2. Fetch point-in-time upstream evidence (strictly available_at <= as_of)
        d_feat = daily_features_fn(as_of) if daily_features_fn else None
        h_feat = htf_features_fn(as_of) if htf_features_fn else None
        f_5m = features_5m_fn(as_of) if features_5m_fn else None
        d_struct = daily_structure_fn(as_of) if daily_structure_fn else "UNCERTAIN"
        h_struct = htf_structure_fn(as_of) if htf_structure_fn else "UNCERTAIN"
        m_ctx = market_context_fn(as_of) if market_context_fn else None
        deriv_ctx = derivatives_context_fn(as_of) if derivatives_context_fn else None

        daily_trend, d_ev = evaluate_timeframe_bias(d_feat, d_struct)
        htf_bias, h_ev = evaluate_timeframe_bias(h_feat, h_struct)
        vol_regime = (m_ctx or {}).get("volatility_regime", "UNCERTAIN")

        # 3. Block new intraday signal creation at or after session-close cutoff
        if as_of.astimezone(IST).time() >= expiry_cutoff:
            _record_ledger(
                bar, as_of, "NO_TRADE", "SESSION_CLOSE_CUTOFF", None,
                [f"SESSION_CLOSE_CUTOFF_{config.session_policy.strict_intraday_expiry_ist}"],
                daily_trend, htf_bias, vol_regime,
            )
            continue

        # 4. Mandatory data-quality, freshness & regime safety gates
        passed_q, q_reasons = check_mandatory_quality_gates(
            bar=bar,
            timeframe=config.primary_timeframe,
            daily_features=d_feat,
            htf_features=h_feat,
            features_5m=f_5m,
            market_context=m_ctx,
            gates=config.quality_gates,
            research_profile=research_profile,
            research_profiles=config.research_profiles,
            as_of=as_of,
            derivatives_context=deriv_ctx,
        )
        if not passed_q:
            _record_ledger(bar, as_of, "NO_TRADE", "QUALITY_GATE", None, q_reasons, daily_trend, htf_bias, vol_regime)
            if record_no_trade_on_bars:
                uid = hashlib.sha256(f"{config.underlying}:{research_profile}:{as_of.isoformat()}:NO_TRADE:{cfg_hash}".encode()).hexdigest()[:24]
                if uid not in seen_uids:
                    seen_uids.add(uid)
                    all_signals.append(
                        ResearchSignalRecord(
                            signal_uid=uid,
                            strategy_name="QUALITY_GATE",
                            underlying=config.underlying,
                            timeframe=config.primary_timeframe,
                            decision="NO_TRADE",
                            lifecycle_status="EXPIRED",
                            signal_timestamp=bar.timestamp,
                            available_at=as_of,
                            expired_at=as_of,
                            daily_trend=daily_trend,
                            htf_bias=htf_bias,
                            volatility_regime=vol_regime,
                            research_profile=research_profile,
                            source_dataset_identities=source_dataset_identities or {},
                            rejection_reasons=q_reasons,
                            strategy_version=config.version,
                            configuration_hash=cfg_hash,
                            dataset_version=dataset_version,
                            confidence_probability=None,
                            execution_authorized=False,
                        )
                    )
            continue

        # 5. Evaluate all enabled rule-based strategies (separately by direction)
        setups = setups_fn(as_of) if setups_fn else []
        chart_pats = chart_patterns_fn(as_of) if chart_patterns_fn else []
        cands_5m = candlestick_5m_fn(as_of) if candlestick_5m_fn else []

        eval_ctx = {
            "bar": bar,
            "as_of": as_of,
            "daily_trend": daily_trend,
            "htf_bias": htf_bias,
            "active_setups": setups,
            "active_chart_patterns": chart_pats,
            "market_context": m_ctx,
            "derivatives_context": deriv_ctx,
            "has_genuine_volume": bool(bar.volume and bar.volume > 0),
        }

        candidates: list[StrategyCandidate] = []
        rejection_notes: list[str] = []
        for s_name, rule_obj, rule_dict, eval_fn in enabled_rules:
            cands = eval_fn(eval_ctx, rule_dict)
            if not cands:
                continue
            if not isinstance(cands, list):
                cands = [cands]
            for cand in cands:
                cand_keys = cand.consumed_episode_keys or ([cand.source_episode_key] if cand.source_episode_key else [])
                if any(k in consumed_episodes for k in cand_keys):
                    rejection_notes.append(f"{s_name}:DUPLICATE_SOURCE_EPISODE_SUPPRESSED:{cand.source_episode_key}")
                    continue
                if rule_obj.require_5m_confirmation:
                    ok_5m, ev_5m = check_5m_entry_confirmation(bar, cand.direction, f_5m, cands_5m)
                    if not ok_5m:
                        rejection_notes.extend([f"{s_name}:{r}" for r in ev_5m])
                        continue
                    cand.supporting_evidence.extend(ev_5m)
                cand.supporting_evidence.extend([*d_ev, *h_ev, f"vol_regime={vol_regime}"])
                if deriv_ctx and research_profile == "DERIVATIVES_ENRICHED_RESEARCH":
                    cand.supporting_evidence.append(f"lagged_eod_pcr={deriv_ctx.get('pcr_oi')}")
                candidates.append(cand)

        decision, winner, conflict_reasons = resolve_strategy_conflicts(candidates)
        if decision == "NO_TRADE" or winner is None:
            all_reasons = (conflict_reasons + rejection_notes) if (conflict_reasons or rejection_notes) else ["NO_ELIGIBLE_STRATEGY_CANDIDATE"]
            _record_ledger(bar, as_of, "NO_TRADE", "CONFLICT_OR_ELIGIBILITY_GATE", None, all_reasons, daily_trend, htf_bias, vol_regime)
            if record_no_trade_on_bars and (conflict_reasons or rejection_notes):
                uid = hashlib.sha256(f"{config.underlying}:{research_profile}:{as_of.isoformat()}:NO_TRADE:{cfg_hash}".encode()).hexdigest()[:24]
                if uid not in seen_uids:
                    seen_uids.add(uid)
                    all_signals.append(
                        ResearchSignalRecord(
                            signal_uid=uid,
                            strategy_name="CONFLICT_OR_CONFIRMATION_GATE",
                            underlying=config.underlying,
                            timeframe=config.primary_timeframe,
                            decision="NO_TRADE",
                            lifecycle_status="EXPIRED",
                            signal_timestamp=bar.timestamp,
                            available_at=as_of,
                            expired_at=as_of,
                            daily_trend=daily_trend,
                            htf_bias=htf_bias,
                            volatility_regime=vol_regime,
                            research_profile=research_profile,
                            source_dataset_identities=source_dataset_identities or {},
                            rejection_reasons=all_reasons[:10],
                            strategy_version=config.version,
                            configuration_hash=cfg_hash,
                            dataset_version=dataset_version,
                            confidence_probability=None,
                            execution_authorized=False,
                        )
                    )
            continue

        # 6. Cooldown & source episode deduplication
        last_i = last_signal_bar_by_dir.get(decision)
        if last_i is not None and (i - last_i) <= config.session_policy.cooldown_bars_same_direction:
            _record_ledger(
                bar, as_of, "NO_TRADE", "COOLDOWN_GATE", winner.source_episode_key or None,
                [f"COOLDOWN_SUPPRESSED_{decision}"], daily_trend, htf_bias, vol_regime,
            )
            continue

        for k in (winner.consumed_episode_keys or ([winner.source_episode_key] if winner.source_episode_key else [])):
            if k:
                consumed_episodes.add(k)

        uid = hashlib.sha256(
            f"{config.underlying}:{research_profile}:{config.primary_timeframe}:{winner.strategy_name}:{decision}:{as_of.isoformat()}:{cfg_hash}".encode()
        ).hexdigest()[:24]
        if uid in seen_uids:
            _record_ledger(
                bar, as_of, "NO_TRADE", "DUPLICATE_UID_GATE", winner.source_episode_key or None,
                ["DUPLICATE_SIGNAL_UID"], daily_trend, htf_bias, vol_regime,
            )
            continue
        seen_uids.add(uid)
        last_signal_bar_by_dir[decision] = i

        _record_ledger(
            bar, as_of, decision, winner.strategy_name, winner.source_episode_key or None,
            [], daily_trend, htf_bias, vol_regime,
        )

        sig = ResearchSignalRecord(
            signal_uid=uid,
            strategy_name=winner.strategy_name,
            underlying=config.underlying,
            timeframe=config.primary_timeframe,
            decision=decision,
            lifecycle_status="ACTIVE",
            signal_timestamp=bar.timestamp,
            available_at=as_of,
            daily_trend=daily_trend,
            htf_bias=htf_bias,
            volatility_regime=vol_regime,
            research_profile=research_profile,
            source_episode_key=winner.source_episode_key or None,
            consumed_episode_keys=winner.consumed_episode_keys,
            invalidation_level=winner.invalidation_level,
            source_dataset_identities=source_dataset_identities or {},
            supporting_evidence=winner.supporting_evidence,
            conflicting_evidence=winner.conflicting_evidence,
            rejection_reasons=rejection_notes[:5],
            metadata_json={
                "source_setup_type": winner.source_setup_type,
                "source_pattern_type": winner.source_pattern_type,
                "source_setup_ids": winner.source_setup_ids,
                "source_pattern_uids": winner.source_pattern_uids,
                "source_timeframe": winner.source_timeframe,
                "source_confirmed_at": winner.source_confirmed_at.isoformat() if winner.source_confirmed_at else None,
                "contributing_strategies": winner.contributing_strategies,
                "eligibility_score": winner.quality_score,
                "close_price": bar.close,
            },
            strategy_version=config.version,
            configuration_hash=cfg_hash,
            dataset_version=dataset_version,
            confidence_probability=None,
            execution_authorized=False,
            generated_bar_index=i,
            ttl_bars=config.session_policy.signal_ttl_bars,
        )
        active_signals.append(sig)
        all_signals.append(sig)
        all_events.append(
            {
                "signal_uid": uid,
                "event_type": "GENERATED",
                "event_timestamp": as_of,
                "previous_status": None,
                "new_status": "ACTIVE",
                "reason": f"triggered_by_{winner.strategy_name}",
            }
        )

    return all_signals, all_events
