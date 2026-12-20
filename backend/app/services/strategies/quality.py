from typing import Any

from app.services.strategies.schemas import ResearchSignalRecord


def audit_strategy_quality(signals: list[ResearchSignalRecord]) -> dict[str, Any]:
    """Audit signal uniqueness, point-in-time timestamp integrity, evidence completeness, and non-execution."""
    seen: set[str] = set()
    dups = 0
    ts_viol = 0
    missing_ev = 0

    for s in signals:
        if s.signal_uid in seen:
            dups += 1
        seen.add(s.signal_uid)
        if s.available_at < s.signal_timestamp:
            ts_viol += 1
        if s.execution_authorized or s.confidence_probability is not None:
            ts_viol += 1
        if s.decision in ("BUY_CE", "BUY_PE") and not s.supporting_evidence:
            missing_ev += 1
        if s.decision == "NO_TRADE" and not s.rejection_reasons:
            missing_ev += 1

    passed = dups == 0 and ts_viol == 0 and missing_ev == 0
    return {
        "total_signals": len(signals),
        "duplicate_signals": dups,
        "timestamp_violations": ts_viol,
        "missing_evidence_count": missing_ev,
        "quality_audit_status": "PASSED" if passed else "FAILED",
    }
