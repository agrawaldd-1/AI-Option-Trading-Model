from typing import Any

from app.services.backtesting.point_in_time import validate_point_in_time_timestamps


def audit_run_leakage(events: list[dict[str, Any]]) -> dict[str, Any]:
    if not events:
        return {
            "leakage_status": "NOT_APPLICABLE",
            "reason": "NO_EXECUTABLE_EVENTS_AUDITED",
            "timestamp_violations": 0,
            "violation_reasons": [],
        }
    violations = 0
    details: list[str] = []
    for ev in events:
        ok, reasons = validate_point_in_time_timestamps(
            decision_timestamp=ev["decision_timestamp"],
            available_at=ev["available_at"],
            quote_timestamp=ev["quote_timestamp"],
            execution_timestamp=ev["execution_timestamp"],
        )
        if not ok:
            violations += 1
            details.extend(reasons)
    return {
        "leakage_status": "PASSED" if violations == 0 else "FAILED",
        "events_audited": len(events),
        "timestamp_violations": violations,
        "violation_reasons": sorted(set(details)),
    }
