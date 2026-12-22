import hashlib
import json
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle

DEFAULT_FROZEN_POLICY_PATH = Path(__file__).resolve().parents[4] / "configs" / "frozen_research_policy_11d5.json"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_frozen_research_policy(policy_path: Path | None = None) -> dict[str, Any]:
    """Load the frozen Phase 11D.5 research policy manifest without mutating state."""
    path = policy_path or DEFAULT_FROZEN_POLICY_PATH
    if not path.exists():
        # Container fallback when /app is mounted at backend/
        alt = Path("/app/configs/frozen_research_policy_11d5.json")
        if alt.exists():
            path = alt
        else:
            raise FileNotFoundError(f"Frozen research policy manifest not found: {path}")
    policy = json.loads(path.read_text(encoding="utf-8"))
    op = policy.get("operating_point", {})
    if op.get("score_type") != "RAW_MOVEMENT_SCORE" or op.get("calibrated_threshold_reused") is not False:
        raise ValueError("Frozen policy must use RAW_MOVEMENT_SCORE and never reuse raw thresholds with calibrated probabilities.")
    prov = op.get("threshold_provenance", {})
    if not prov.get("fitted_before_scoring_period") or prov.get("holdout_inspected") is not False:
        raise ValueError("Frozen policy threshold provenance violated.")
    return policy


def verify_frozen_policy_artifacts(policy: dict[str, Any]) -> tuple[bool, list[str]]:
    """Verify raw artifact, calibrated artifact, and canonical feature schema checksums."""
    reasons: list[str] = []
    cand = policy.get("primary_candidate", {})
    checks = [
        ("RAW_ARTIFACT", cand.get("raw_artifact_path"), cand.get("raw_artifact_checksum")),
        ("CALIBRATED_ARTIFACT", cand.get("calibrated_artifact_path"), cand.get("calibrated_artifact_checksum")),
        ("FEATURE_SCHEMA", cand.get("feature_schema_path"), cand.get("feature_schema_checksum")),
    ]
    for label, p_str, exp_hash in checks:
        if not p_str or not exp_hash:
            reasons.append(f"MISSING_{label}_PROVENANCE")
            continue
        p = Path(p_str)
        if not p.exists() or not p.is_file() or p.is_symlink():
            reasons.append(f"{label}_NOT_FOUND")
            continue
        if _sha256_file(p) != exp_hash:
            reasons.append(f"{label}_CHECKSUM_MISMATCH")
    return len(reasons) == 0, reasons


def check_independent_holdout_readiness(db: Session, policy: dict[str, Any]) -> dict[str, Any]:
    """
    Count genuinely unseen post-2026-11-09 NIFTY 5M sessions without inspecting labels
    or tuning any model parameter.
    """
    proto = policy.get("independent_holdout_protocol", {})
    min_req = int(proto.get("min_required_sessions", 60))
    inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:NIFTY50-INDEX").limit(1)).scalar_one_or_none()
    eligible_sessions = 0
    if inst is not None:
        from datetime import datetime, timezone

        cutoff_utc = datetime(2026, 11, 9, 18, 30, tzinfo=timezone.utc)
        eligible_sessions = int(
            db.execute(
                select(func.count(func.distinct(func.date(MarketCandle.timestamp)))).where(
                    MarketCandle.instrument_id == inst.id,
                    MarketCandle.timeframe == "5m",
                    MarketCandle.quality_status == "VALID",
                    MarketCandle.timestamp > cutoff_utc,
                )
            ).scalar_one()
        )
    return {
        "holdout_status": "READY_FOR_UNSEEN_EVALUATION" if eligible_sessions >= min_req else "INDEPENDENT_HOLDOUT_PENDING",
        "cutoff_date_ist": proto.get("cutoff_date_ist", "2026-11-09"),
        "min_required_sessions": min_req,
        "eligible_sessions_available": eligible_sessions,
        "tune_on_holdout_allowed": False,
        "labels_inspected": False,
    }
