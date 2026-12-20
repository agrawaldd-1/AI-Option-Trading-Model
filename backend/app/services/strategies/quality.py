from collections import Counter
from typing import Any

from app.services.patterns.geometry import IST
from app.services.strategies.lifecycle import parse_ist_cutoff, session_cutoff_utc_for
from app.services.strategies.schemas import DecisionLedgerRecord, ResearchSignalRecord


def audit_strategy_quality(
    signals: list[ResearchSignalRecord],
    ledger: list[DecisionLedgerRecord] | None = None,
    *,
    processed_bars: int | None = None,
    strict_intraday_expiry_ist: str = "15:30",
    source_dataset_identities: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Phase 10.2 enforceable strategy quality audit:
    - Signal UID uniqueness & grouped source episode uniqueness
    - Directional signals must carry non-empty source_episode_key
    - Duplicate ledger decision_timestamp detection
    - Signal <-> Ledger directional decision reconciliation
    - Point-in-time timestamp integrity & session-close cutoff enforcement
    - Non-execution & null confidence_probability enforcement
    """
    seen_uids: set[str] = set()
    seen_episodes: set[str] = set()
    dups = 0
    dup_episodes = 0
    missing_episode_ids = 0
    ts_viol = 0
    missing_ev = 0
    session_close_viol = 0
    expiry_cutoff = parse_ist_cutoff(strict_intraday_expiry_ist)

    for s in signals:
        if s.signal_uid in seen_uids:
            dups += 1
        seen_uids.add(s.signal_uid)

        if s.decision in ("BUY_CE", "BUY_PE"):
            keys = s.consumed_episode_keys or ([s.source_episode_key] if s.source_episode_key else [])
            if not keys:
                missing_episode_ids += 1
            for k in keys:
                if k in seen_episodes:
                    dup_episodes += 1
                seen_episodes.add(k)

            if s.available_at.astimezone(IST).time() >= expiry_cutoff:
                session_close_viol += 1
            if s.expired_at is not None:
                sig_cutoff = session_cutoff_utc_for(s.available_at, strict_intraday_expiry_ist)
                if s.expired_at > sig_cutoff:
                    session_close_viol += 1
            if not s.supporting_evidence:
                missing_ev += 1
        elif s.decision == "NO_TRADE" and not s.rejection_reasons:
            missing_ev += 1

        if s.available_at < s.signal_timestamp:
            ts_viol += 1
        if s.execution_authorized or s.confidence_probability is not None:
            ts_viol += 1

    dup_ledger_ts = 0
    signal_ledger_mismatches = 0
    reconcile_ok = True
    buy_ce = sum(1 for s in signals if s.decision == "BUY_CE")
    buy_pe = sum(1 for s in signals if s.decision == "BUY_PE")
    no_trade = 0
    rej_counts: Counter[str] = Counter()
    dup_suppressions = 0

    if ledger is not None:
        seen_ledger_ts: set[Any] = set()
        for r in ledger:
            if r.decision_timestamp in seen_ledger_ts:
                dup_ledger_ts += 1
            seen_ledger_ts.add(r.decision_timestamp)
            for reason in r.rejection_reasons:
                key = reason.split(":")[0] if ":" in reason else reason
                rej_counts[key] += 1
                if "DUPLICATE_SOURCE_EPISODE_SUPPRESSED" in reason:
                    dup_suppressions += 1

        buy_ce = sum(1 for r in ledger if r.decision == "BUY_CE")
        buy_pe = sum(1 for r in ledger if r.decision == "BUY_PE")
        no_trade = sum(1 for r in ledger if r.decision == "NO_TRADE")

        dir_sigs = {(s.available_at, s.decision, s.strategy_name) for s in signals if s.decision in ("BUY_CE", "BUY_PE")}
        dir_ledg = {(r.available_at, r.decision, r.strategy_name) for r in ledger if r.decision in ("BUY_CE", "BUY_PE")}
        if dir_sigs != dir_ledg or len(dir_sigs) != sum(1 for s in signals if s.decision in ("BUY_CE", "BUY_PE")):
            signal_ledger_mismatches = len(dir_sigs.symmetric_difference(dir_ledg)) + abs(
                sum(1 for s in signals if s.decision in ("BUY_CE", "BUY_PE")) - (buy_ce + buy_pe)
            )

        if dup_ledger_ts > 0 or signal_ledger_mismatches > 0:
            reconcile_ok = False
        if processed_bars is not None and (len(ledger) != processed_bars or (buy_ce + buy_pe + no_trade) != processed_bars):
            reconcile_ok = False

    passed = (
        dups == 0
        and dup_episodes == 0
        and missing_episode_ids == 0
        and dup_ledger_ts == 0
        and signal_ledger_mismatches == 0
        and ts_viol == 0
        and missing_ev == 0
        and session_close_viol == 0
        and reconcile_ok
    )
    return {
        "total_signals": len(signals),
        "duplicate_signals": dups,
        "duplicate_source_episodes": dup_episodes,
        "missing_source_episodes": missing_episode_ids,
        "duplicate_ledger_timestamps": dup_ledger_ts,
        "signal_ledger_mismatches": signal_ledger_mismatches,
        "duplicate_episode_suppressions": dup_suppressions,
        "unique_source_episodes": len(seen_episodes),
        "timestamp_violations": ts_viol + session_close_viol,
        "session_close_violations": session_close_viol,
        "missing_evidence_count": missing_ev,
        "decision_reconciliation_passed": reconcile_ok,
        "buy_ce_count": buy_ce,
        "buy_pe_count": buy_pe,
        "no_trade_count": no_trade,
        "rejection_reason_counts": dict(rej_counts.most_common(25)),
        "source_dataset_identities": source_dataset_identities or {},
        "quality_audit_status": "PASSED" if passed else "FAILED",
    }
