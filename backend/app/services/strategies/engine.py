import hashlib
from datetime import datetime
from typing import Any, Callable, Sequence

import app.services.strategies.evaluators  # noqa: F401
from app.services.patterns.geometry import CandleBar
from app.services.strategies.configuration import StrategiesConfig
from app.services.strategies.conflict_resolution import resolve_strategy_conflicts
from app.services.strategies.data_quality_filters import check_mandatory_quality_gates
from app.services.strategies.entry_confirmation import check_5m_entry_confirmation
from app.services.strategies.lifecycle import update_signal_lifecycle
from app.services.strategies.multi_timeframe_trend import evaluate_timeframe_bias
from app.services.strategies.registry import STRATEGY_REGISTRY
from app.services.strategies.schemas import ResearchSignalRecord, StrategyCandidate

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
    dataset_version: str = "v1",
    cancel_check: Callable[[], bool] | None = None,
    record_no_trade_on_bars: bool = False,
) -> tuple[list[ResearchSignalRecord], list[dict[str, Any]]]:
    """
    Chronological, strictly causal Phase 10 Rule-Based Strategy Engine.
    Evaluates completed 5M bars using point-in-time Daily, 1H, 15M, Options/Volatility context.
    Produces unvalidated research decisions (BUY_CE, BUY_PE, NO_TRADE) with execution_authorized=False.
    """
    if not bars_5m:
        return [], []

    cfg_hash = config.config_hash
    enabled_rules = [
        (name, rule, rule.model_dump(), STRATEGY_REGISTRY.get_evaluator(name))
        for name, rule in config.strategies.items()
        if rule.enabled
    ]

    active_signals: list[ResearchSignalRecord] = []
    all_signals: list[ResearchSignalRecord] = []
    all_events: list[dict[str, Any]] = []
    seen_uids: set[str] = set()
    last_signal_bar_by_dir: dict[str, int] = {}

    for i, bar in enumerate(bars_5m):
        if cancel_check is not None and i % 500 == 0 and cancel_check():
            raise RuntimeError("Strategy replay cancelled.")

        as_of = bar.candle_close_time

        # 1. Update active signal lifecycles
        still_active: list[ResearchSignalRecord] = []
        for sig in active_signals:
            ev = update_signal_lifecycle(sig, bar, i)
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

        daily_trend, d_ev = evaluate_timeframe_bias(d_feat, d_struct)
        htf_bias, h_ev = evaluate_timeframe_bias(h_feat, h_struct)
        vol_regime = (m_ctx or {}).get("volatility_regime", "UNCERTAIN")

        # 3. Mandatory data-quality & regime safety gates
        passed_q, q_reasons = check_mandatory_quality_gates(
            bar=bar,
            timeframe=config.primary_timeframe,
            daily_features=d_feat,
            htf_features=h_feat,
            market_context=m_ctx,
            gates=config.quality_gates,
        )
        if not passed_q:
            if record_no_trade_on_bars:
                uid = hashlib.sha256(f"{config.underlying}:{as_of.isoformat()}:NO_TRADE:{cfg_hash}".encode()).hexdigest()[:24]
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
                            rejection_reasons=q_reasons,
                            strategy_version=config.version,
                            configuration_hash=cfg_hash,
                            dataset_version=dataset_version,
                            confidence_probability=None,
                            execution_authorized=False,
                        )
                    )
            continue

        # 4. Evaluate all enabled rule-based strategies
        setups = setups_fn(as_of) if setups_fn else []
        chart_pats = chart_patterns_fn(as_of) if chart_patterns_fn else []
        cands_5m = candlestick_5m_fn(as_of) if candlestick_5m_fn else []

        eval_ctx = {
            "bar": bar,
            "daily_trend": daily_trend,
            "htf_bias": htf_bias,
            "active_setups": setups,
            "active_chart_patterns": chart_pats,
            "market_context": m_ctx,
        }

        candidates: list[StrategyCandidate] = []
        rejection_notes: list[str] = []
        for s_name, rule_obj, rule_dict, eval_fn in enabled_rules:
            cand = eval_fn(eval_ctx, rule_dict)
            if cand is None:
                continue
            if rule_obj.require_5m_confirmation:
                ok_5m, ev_5m = check_5m_entry_confirmation(bar, cand.direction, f_5m, cands_5m)
                if not ok_5m:
                    rejection_notes.extend([f"{s_name}:{r}" for r in ev_5m])
                    continue
                cand.supporting_evidence.extend(ev_5m)
            cand.supporting_evidence.extend([*d_ev, *h_ev, f"vol_regime={vol_regime}"])
            candidates.append(cand)

        decision, winner, conflict_reasons = resolve_strategy_conflicts(candidates)
        if decision == "NO_TRADE" or winner is None:
            if record_no_trade_on_bars and (conflict_reasons or rejection_notes):
                uid = hashlib.sha256(f"{config.underlying}:{as_of.isoformat()}:NO_TRADE:{cfg_hash}".encode()).hexdigest()[:24]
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
                            rejection_reasons=(conflict_reasons + rejection_notes)[:10],
                            strategy_version=config.version,
                            configuration_hash=cfg_hash,
                            dataset_version=dataset_version,
                            confidence_probability=None,
                            execution_authorized=False,
                        )
                    )
            continue

        # 5. Cooldown & duplicate prevention
        last_i = last_signal_bar_by_dir.get(decision)
        if last_i is not None and (i - last_i) <= config.session_policy.cooldown_bars_same_direction:
            continue

        uid = hashlib.sha256(
            f"{config.underlying}:{config.primary_timeframe}:{winner.strategy_name}:{decision}:{as_of.isoformat()}:{cfg_hash}".encode()
        ).hexdigest()[:24]
        if uid in seen_uids:
            continue
        seen_uids.add(uid)
        last_signal_bar_by_dir[decision] = i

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
            supporting_evidence=winner.supporting_evidence,
            conflicting_evidence=winner.conflicting_evidence,
            rejection_reasons=rejection_notes[:5],
            metadata_json={
                "source_setup_type": winner.source_setup_type,
                "source_pattern_type": winner.source_pattern_type,
                "quality_score": winner.quality_score,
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
