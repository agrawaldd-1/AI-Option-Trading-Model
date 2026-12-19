import math
from typing import Any


def audit_volatility_replay_quality(
    snapshots: list[dict[str, Any]],
) -> dict[str, Any]:
    """Audit snapshot uniqueness, timestamp integrity, and absence of non-finite numbers."""
    seen = set()
    dups = 0
    ts_viol = 0
    non_finite = 0

    for s in snapshots:
        key = (s["timeframe"], s["timestamp"])
        if key in seen:
            dups += 1
        seen.add(key)
        if s["available_at"] < s["timestamp"]:
            ts_viol += 1
        vix_j = s.get("vix_json") or {}
        reg_j = s.get("regime_json") or {}
        if vix_j.get("is_stale") and "vix_percentile" in (reg_j.get("available_features") or []):
            ts_viol += 1
        for k in ("vix_value", "realized_volatility", "atm_iv", "iv_rv_ratio"):
            val = s.get(k)
            if val is not None and not math.isfinite(val):
                non_finite += 1

    passed = dups == 0 and ts_viol == 0 and non_finite == 0 and len(snapshots) > 0
    return {
        "total_snapshots": len(snapshots),
        "duplicate_snapshots": dups,
        "timestamp_violations": ts_viol,
        "non_finite_values": non_finite,
        "quality_audit_status": "PASSED" if passed else "FAILED",
    }
