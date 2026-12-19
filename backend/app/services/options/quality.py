from typing import Any

from app.services.options.schemas import CanonicalOptionChainSnapshot


def audit_options_replay_quality(
    snapshots: list[CanonicalOptionChainSnapshot],
    analysis_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Audit snapshot uniqueness, point-in-time timestamp integrity, and EOD coverage completeness.
    """
    seen_ids = {s.snapshot_id for s in snapshots}
    dup_count = len(snapshots) - len(seen_ids)

    ts_violations = sum(
        1 for s in snapshots if s.available_at < s.exchange_timestamp
    )

    complete_chains = sum(1 for s in snapshots if s.coverage_status == "COMPLETE")
    partial_chains = sum(1 for s in snapshots if s.coverage_status == "PARTIAL")
    passed = dup_count == 0 and ts_violations == 0 and len(snapshots) == len(analysis_rows)

    return {
        "total_snapshots": len(snapshots),
        "complete_chains": complete_chains,
        "partial_chains": partial_chains,
        "duplicate_snapshots": dup_count,
        "timestamp_violations": ts_violations,
        "quality_audit_status": "PASSED" if passed else "FAILED",
    }
