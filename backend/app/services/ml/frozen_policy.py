import hashlib
import json
from datetime import datetime, time, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.features import MarketFeature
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


def check_independent_holdout_readiness(
    db: Session,
    policy: dict[str, Any],
    *,
    min_bars_per_session: int = 70,
) -> dict[str, Any]:
    """
    Count genuinely unseen post-2026-11-09 IST NIFTY 5M sessions that are:
      1. Completed (reach >= 15:20 IST / 09:50 UTC and have >= min_bars_per_session bars),
      2. Quality-validated (MarketCandle.quality_status == 'VALID' with non-null available_at),
      3. Matched timestamp-for-timestamp against valid live canonical 99-feature rows
         (`MarketFeature.feature_version == 'CANONICAL_99_LIVE_V1'`,
         `available_at >= candle_close_time`, >= min_bars_per_session matched timestamps),
      4. Free of unrecovered DataGapRecord entries.
    Never inspects holdout outcomes or labels.
    """
    proto = policy.get("independent_holdout_protocol", {})
    live_feat_ver = "CANONICAL_99_LIVE_V1"
    min_req = int(proto.get("min_required_sessions", 60))

    inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:NIFTY50-INDEX").limit(1)).scalar_one_or_none()
    eligible_sessions = 0
    candidate_sessions = 0
    incomplete_or_gap_sessions = 0
    if inst is not None:
        from app.models.live_data import DataGapRecord

        cutoff_utc = datetime(2026, 11, 9, 18, 30, tzinfo=timezone.utc)
        gap_dates = {
            r[0]
            for r in db.execute(
                select(func.date(func.timezone("Asia/Kolkata", DataGapRecord.gap_start)))
                .where(
                    DataGapRecord.instrument_symbol == "NSE:NIFTY50-INDEX",
                    DataGapRecord.recovered.is_(False),
                )
            ).all()
        }
        ist_date = func.date(func.timezone("Asia/Kolkata", MarketCandle.timestamp))
        candle_rows = db.execute(
            select(
                ist_date.label("sess_date"),
                func.count(func.distinct(MarketCandle.timestamp)).label("bar_cnt"),
                func.max(MarketCandle.timestamp).label("max_ts"),
            )
            .where(
                MarketCandle.instrument_id == inst.id,
                MarketCandle.timeframe == "5m",
                MarketCandle.quality_status == "VALID",
                MarketCandle.available_at.is_not(None),
                MarketCandle.source_version.notin_(("UNVERIFIED_TEST_ARTIFACT", "test_seed", "FYERS_LIVE_V3_DIAG")),
                MarketCandle.timestamp > cutoff_utc,
            )
            .group_by(ist_date)
        ).all()

        # Exact timestamp-to-timestamp INNER JOIN matching live canonical features to completed candles
        matched_rows = db.execute(
            select(
                ist_date.label("sess_date"),
                func.count(func.distinct(MarketCandle.timestamp)).label("matched_cnt"),
            )
            .select_from(MarketCandle)
            .join(
                MarketFeature,
                (MarketFeature.instrument_id == MarketCandle.instrument_id)
                & (MarketFeature.timeframe == MarketCandle.timeframe)
                & (MarketFeature.timestamp == MarketCandle.timestamp),
            )
            .where(
                MarketCandle.instrument_id == inst.id,
                MarketCandle.timeframe == "5m",
                MarketCandle.quality_status == "VALID",
                MarketCandle.available_at.is_not(None),
                MarketCandle.source_version.notin_(("UNVERIFIED_TEST_ARTIFACT", "test_seed", "FYERS_LIVE_V3_DIAG")),
                MarketCandle.timestamp > cutoff_utc,
                MarketFeature.feature_version == live_feat_ver,
                MarketFeature.quality_status == "VALID",
                MarketFeature.available_at >= MarketFeature.candle_close_time,
            )
            .group_by(ist_date)
        ).all()
        matched_counts = {r.sess_date: int(r.matched_cnt) for r in matched_rows}

        for r in candle_rows:
            candidate_sessions += 1
            max_ts_utc = r.max_ts.astimezone(timezone.utc) if r.max_ts.tzinfo else r.max_ts.replace(tzinfo=timezone.utc)
            is_completed = int(r.bar_cnt) >= min_bars_per_session and max_ts_utc.time() >= time(9, 50)
            has_matched_features = matched_counts.get(r.sess_date, 0) >= min_bars_per_session
            has_unrecovered_gap = r.sess_date in gap_dates
            if is_completed and has_matched_features and not has_unrecovered_gap:
                eligible_sessions += 1
            else:
                incomplete_or_gap_sessions += 1

    return {
        "holdout_status": "READY_FOR_UNSEEN_EVALUATION" if eligible_sessions >= min_req else "INDEPENDENT_HOLDOUT_PENDING",
        "cutoff_date_ist": proto.get("cutoff_date_ist", "2026-11-09"),
        "min_required_sessions": min_req,
        "min_bars_per_completed_session": min_bars_per_session,
        "candidate_sessions_seen": candidate_sessions,
        "incomplete_or_gap_sessions_excluded": incomplete_or_gap_sessions,
        "eligible_sessions_available": eligible_sessions,
        "feature_version_checked": live_feat_ver,
        "matched_canonical_live_feature_version": live_feat_ver,
        "tune_on_holdout_allowed": False,
        "labels_inspected": False,
    }
