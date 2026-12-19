from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.chart_patterns import (
    ChartPatternAnchor,
    ChartPatternBoundary,
    ChartPatternDefinitionModel,
    ChartPatternLifecycleEvent,
    DetectedChartPattern,
)
from app.services.chart_patterns.base import ChartLifecycleEventRecord, ChartPatternResult
from app.services.chart_patterns.configuration import ChartPatternsConfig
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY


def _dec(v: float | None) -> Decimal | None:
    return Decimal(str(round(v, 6))) if v is not None else None


class ChartPatternRepository:
    """Idempotent persistence and point-in-time reconstruction for Phase 7 chart patterns."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def sync_definitions(self, config: ChartPatternsConfig) -> dict[str, int]:
        cfg_hash = config.config_hash
        for ptype, rule in config.patterns.items():
            defn = CHART_PATTERN_REGISTRY.get_definition(ptype)
            stmt = (
                pg_insert(ChartPatternDefinitionModel)
                .values(
                    pattern_type=defn.pattern_type,
                    category=defn.category,
                    direction_hypothesis=defn.direction_hypothesis,
                    required_swings=defn.required_swings,
                    version=config.version,
                    configuration_json=rule.model_dump(mode="json"),
                    configuration_hash=cfg_hash,
                    enabled=rule.enabled,
                )
                .on_conflict_do_nothing(constraint="uq_cp_def_type_ver_hash")
            )
            self._db.execute(stmt)
        self._db.commit()

        rows = self._db.execute(
            select(ChartPatternDefinitionModel.pattern_type, ChartPatternDefinitionModel.id).where(
                ChartPatternDefinitionModel.version == config.version,
                ChartPatternDefinitionModel.configuration_hash == cfg_hash,
            )
        ).all()
        return {r[0]: int(r[1]) for r in rows}

    def persist_patterns(
        self,
        instrument_id: int,
        timeframe: str,
        patterns: list[ChartPatternResult],
        events: list[ChartLifecycleEventRecord],
        def_id_map: dict[str, int],
        dataset_version: str,
        batch_size: int = 500,
    ) -> int:
        if not patterns:
            return 0
        uid_to_id: dict[str, int] = {}
        for i in range(0, len(patterns), batch_size):
            chunk = patterns[i : i + batch_size]
            rows = [
                {
                    "pattern_uid": p.pattern_uid,
                    "instrument_id": instrument_id,
                    "timeframe": timeframe,
                    "definition_id": def_id_map[p.pattern_type],
                    "pattern_type": p.pattern_type,
                    "category": p.category,
                    "direction_hypothesis": p.direction_hypothesis,
                    "status": p.status,
                    "formation_start": p.formation_start,
                    "formation_end": p.formation_end,
                    "detected_at": p.detected_at,
                    "available_at": p.available_at,
                    "confirmed_at": p.confirmed_at,
                    "invalidated_at": p.invalidated_at,
                    "expired_at": p.expired_at,
                    "breakout_timestamp": p.breakout_timestamp,
                    "breakout_direction": p.breakout_direction,
                    "retest_status": p.retest_status,
                    "reference_boundary": _dec(p.reference_boundary),
                    "invalidation_level": _dec(p.invalidation_level),
                    "pattern_height": p.pattern_height,
                    "geometry_score": p.geometry_score,
                    "confidence_probability": None,
                    "volume_confirmation_status": p.volume_confirmation_status,
                    "evidence_json": p.evidence,
                    "conflicting_evidence_json": p.conflicting_evidence,
                    "pattern_version": p.pattern_version,
                    "feature_version": p.feature_version,
                    "structure_version": p.structure_version,
                    "configuration_hash": p.configuration_hash,
                    "dataset_version": dataset_version,
                }
                for p in chunk
            ]
            stmt = (
                pg_insert(DetectedChartPattern)
                .values(rows)
                .on_conflict_do_update(
                    constraint="uq_detected_cp_uid_ds",
                    set_={
                        "status": pg_insert(DetectedChartPattern).excluded.status,
                        "confirmed_at": pg_insert(DetectedChartPattern).excluded.confirmed_at,
                        "invalidated_at": pg_insert(DetectedChartPattern).excluded.invalidated_at,
                        "expired_at": pg_insert(DetectedChartPattern).excluded.expired_at,
                        "breakout_timestamp": pg_insert(DetectedChartPattern).excluded.breakout_timestamp,
                        "breakout_direction": pg_insert(DetectedChartPattern).excluded.breakout_direction,
                        "retest_status": pg_insert(DetectedChartPattern).excluded.retest_status,
                    },
                )
                .returning(DetectedChartPattern.id, DetectedChartPattern.pattern_uid)
            )
            for pid, puid in self._db.execute(stmt).all():
                uid_to_id[puid] = int(pid)

        anchor_rows = []
        boundary_rows = []
        for p in patterns:
            pid = uid_to_id.get(p.pattern_uid)
            if pid is None:
                continue
            for a in p.anchors:
                anchor_rows.append(
                    {
                        "chart_pattern_id": pid,
                        "role": a.role,
                        "swing_uid": a.swing_id,
                        "swing_type": a.swing_type,
                        "price": _dec(a.price),
                        "pivot_timestamp": a.pivot_timestamp,
                        "confirmation_timestamp": a.confirmation_timestamp,
                        "available_at": a.available_at,
                    }
                )
            for b in p.boundaries:
                boundary_rows.append(
                    {
                        "chart_pattern_id": pid,
                        "boundary_name": b.boundary_name,
                        "slope": b.slope,
                        "intercept": b.intercept,
                        "start_bar_index": b.start_bar_index,
                        "end_bar_index": b.end_bar_index,
                        "start_price": _dec(b.start_price),
                        "end_price": _dec(b.end_price),
                        "residual_atr": b.residual_atr,
                        "touches": b.touches,
                    }
                )

        for i in range(0, len(anchor_rows), batch_size):
            self._db.execute(
                pg_insert(ChartPatternAnchor)
                .values(anchor_rows[i : i + batch_size])
                .on_conflict_do_nothing(constraint="uq_cp_anchor_identity")
            )
        for i in range(0, len(boundary_rows), batch_size):
            self._db.execute(
                pg_insert(ChartPatternBoundary)
                .values(boundary_rows[i : i + batch_size])
                .on_conflict_do_nothing(constraint="uq_cp_boundary_identity")
            )

        ev_rows = [
            {
                "chart_pattern_id": uid_to_id[ev.pattern_uid],
                "event_type": ev.event_type,
                "event_timestamp": ev.event_timestamp,
                "available_at": ev.available_at,
                "previous_status": ev.previous_status,
                "new_status": ev.new_status,
                "trigger_close": _dec(ev.trigger_close),
                "reference_boundary": _dec(ev.reference_boundary),
                "event_evidence": ev.evidence,
            }
            for ev in events
            if ev.pattern_uid in uid_to_id
        ]
        for i in range(0, len(ev_rows), batch_size):
            self._db.execute(
                pg_insert(ChartPatternLifecycleEvent)
                .values(ev_rows[i : i + batch_size])
                .on_conflict_do_nothing(constraint="uq_cp_lifecycle_identity")
            )
        self._db.flush()
        return len(uid_to_id)

    def reconstruct_as_of(
        self,
        patterns: list[DetectedChartPattern],
        as_of_timestamp: datetime | None,
    ) -> dict[int, dict[str, Any]]:
        """Reconstruct exact status, breakout_direction, retest_status, and timestamps at as_of_timestamp."""
        if as_of_timestamp is None or not patterns:
            return {
                p.id: {
                    "status": p.status,
                    "breakout_direction": p.breakout_direction,
                    "retest_status": p.retest_status,
                    "confirmed_at": p.confirmed_at,
                    "invalidated_at": p.invalidated_at,
                    "expired_at": p.expired_at,
                    "breakout_timestamp": p.breakout_timestamp,
                    "reference_boundary": float(p.reference_boundary) if p.reference_boundary is not None else None,
                    "invalidation_level": float(p.invalidation_level) if p.invalidation_level is not None else None,
                }
                for p in patterns
            }
        pids = [p.id for p in patterns]
        ev_rows = list(
            self._db.execute(
                select(ChartPatternLifecycleEvent)
                .where(
                    ChartPatternLifecycleEvent.chart_pattern_id.in_(pids),
                    ChartPatternLifecycleEvent.available_at <= as_of_timestamp,
                )
                .order_by(ChartPatternLifecycleEvent.available_at.asc(), ChartPatternLifecycleEvent.id.asc())
            )
            .scalars()
            .all()
        )
        out: dict[int, dict[str, Any]] = {}
        for p in patterns:
            is_swapped_bearish_neutral = (
                p.direction_hypothesis == "NEUTRAL"
                and p.breakout_direction == "BEARISH"
                and p.status == "CONFIRMED"
            )
            orig_ref = float(p.invalidation_level) if (is_swapped_bearish_neutral and p.invalidation_level is not None) else (
                float(p.reference_boundary) if p.reference_boundary is not None else None
            )
            orig_inv = float(p.reference_boundary) if (is_swapped_bearish_neutral and p.reference_boundary is not None) else (
                float(p.invalidation_level) if p.invalidation_level is not None else None
            )
            out[p.id] = {
                "status": "PENDING_CONFIRMATION",
                "breakout_direction": None,
                "retest_status": "NONE",
                "confirmed_at": None,
                "invalidated_at": None,
                "expired_at": None,
                "breakout_timestamp": None,
                "reference_boundary": orig_ref,
                "invalidation_level": orig_inv,
            }
        pat_map = {p.id: p for p in patterns}
        for ev in ev_rows:
            p = pat_map[ev.chart_pattern_id]
            st = out[ev.chart_pattern_id]
            st["status"] = ev.new_status
            if ev.event_type == "DETECTED" and ev.reference_boundary is not None:
                st["reference_boundary"] = float(ev.reference_boundary)
            elif ev.event_type == "CONFIRMED":
                st["breakout_direction"] = p.breakout_direction
                st["retest_status"] = "RETEST_PENDING"
                st["confirmed_at"] = ev.available_at
                st["breakout_timestamp"] = ev.available_at
                if ev.reference_boundary is not None:
                    st["reference_boundary"] = float(ev.reference_boundary)
                if p.invalidation_level is not None:
                    st["invalidation_level"] = float(p.invalidation_level)
            elif ev.event_type == "INVALIDATED":
                st["invalidated_at"] = ev.available_at
            elif ev.event_type == "EXPIRED":
                st["expired_at"] = ev.available_at
            elif ev.event_type == "RETEST_CONFIRMED":
                st["retest_status"] = "RETEST_CONFIRMED"
            elif ev.event_type == "POST_CONFIRMATION_FAILURE":
                st["retest_status"] = "RETEST_FAILED"
            elif ev.event_type == "RETEST_EXPIRED":
                st["retest_status"] = "RETEST_EXPIRED"
        return out
