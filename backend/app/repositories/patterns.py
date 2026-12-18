from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.patterns import (
    DetectedPattern,
    PatternDefinitionModel,
    PatternLifecycleEvent,
)
from app.services.patterns.base import PatternDetectionResult
from app.services.patterns.configuration import CandlestickConfig
from app.services.patterns.confirmation import LifecycleEventRecord
from app.services.patterns.registry import PATTERN_REGISTRY


class PatternRepository:
    """Idempotent persistence and point-in-time query repository for Phase 5 patterns."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def sync_definitions(self, config: CandlestickConfig) -> dict[str, int]:
        cfg_hash = config.config_hash
        for pat_name, pat_cfg in config.patterns.items():
            defn = PATTERN_REGISTRY.get_definition(pat_name)
            stmt = (
                pg_insert(PatternDefinitionModel)
                .values(
                    pattern_name=defn.pattern_name,
                    pattern_family=defn.pattern_family,
                    direction=defn.direction,
                    required_candles=defn.required_candles,
                    version=config.version,
                    configuration_json=pat_cfg.model_dump(mode="json"),
                    configuration_hash=cfg_hash,
                    enabled=pat_cfg.enabled,
                )
                .on_conflict_do_nothing(constraint="uq_pattern_def_name_ver_hash")
            )
            self._db.execute(stmt)
        self._db.commit()

        rows = self._db.execute(
            select(PatternDefinitionModel.pattern_name, PatternDefinitionModel.id).where(
                PatternDefinitionModel.version == config.version,
                PatternDefinitionModel.configuration_hash == cfg_hash,
            )
        ).all()
        return {r[0]: r[1] for r in rows}

    def upsert_detections_and_events(
        self,
        instrument_id: int,
        timeframe: str,
        patterns: list[PatternDetectionResult],
        events: list[LifecycleEventRecord],
        def_id_map: dict[str, int],
        dataset_version: str = "v1",
        batch_size: int = 1000,
    ) -> int:
        if not patterns:
            return 0

        key_to_id: dict[tuple[str, datetime], int] = {}
        for i in range(0, len(patterns), batch_size):
            chunk = patterns[i : i + batch_size]
            rows = [
                {
                    "instrument_id": instrument_id,
                    "timeframe": timeframe,
                    "pattern_definition_id": def_id_map[p.pattern_name],
                    "pattern_name": p.pattern_name,
                    "direction": p.direction,
                    "pattern_version": p.pattern_version,
                    "feature_version": p.feature_version,
                    "dataset_version": dataset_version,
                    "config_hash": p.config_hash,
                    "pattern_start_timestamp": p.pattern_start_timestamp,
                    "pattern_end_timestamp": p.pattern_end_timestamp,
                    "detected_at": p.detected_at,
                    "available_at": p.available_at,
                    "pattern_high": Decimal(str(round(p.pattern_high, 6))),
                    "pattern_low": Decimal(str(round(p.pattern_low, 6))),
                    "confirmation_level": Decimal(str(round(p.confirmation_level, 6))),
                    "invalidation_level": Decimal(str(round(p.invalidation_level, 6))),
                    "context_status": p.context_status,
                    "confirmation_status": p.confirmation_status,
                    "breakout_direction": p.breakout_direction,
                    "confirmed_at": p.confirmed_at,
                    "invalidated_at": p.invalidated_at,
                    "geometry_score": p.geometry_score,
                    "confidence_probability": None,
                    "data_quality": p.data_quality,
                    "evidence_json": p.evidence,
                }
                for p in chunk
            ]

            stmt = (
                pg_insert(DetectedPattern)
                .values(rows)
                .on_conflict_do_update(
                    constraint="uq_detected_patterns_inst_tf_def_end_vers",
                    set_={
                        "context_status": pg_insert(DetectedPattern).excluded.context_status,
                        "confirmation_status": pg_insert(DetectedPattern).excluded.confirmation_status,
                        "breakout_direction": pg_insert(DetectedPattern).excluded.breakout_direction,
                        "confirmed_at": pg_insert(DetectedPattern).excluded.confirmed_at,
                        "invalidated_at": pg_insert(DetectedPattern).excluded.invalidated_at,
                        "geometry_score": pg_insert(DetectedPattern).excluded.geometry_score,
                        "evidence_json": pg_insert(DetectedPattern).excluded.evidence_json,
                    },
                )
                .returning(
                    DetectedPattern.id,
                    DetectedPattern.pattern_name,
                    DetectedPattern.pattern_end_timestamp,
                )
            )
            for pid, pname, pend in self._db.execute(stmt).all():
                key_to_id[(pname, pend)] = int(pid)

        # Persist immutable lifecycle events idempotently
        event_rows = []
        for ev in events:
            pid = key_to_id.get(ev.pattern_key)
            if pid is None:
                continue
            event_rows.append(
                {
                    "pattern_id": pid,
                    "event_type": ev.event_type,
                    "event_timestamp": ev.event_timestamp,
                    "available_at": ev.available_at,
                    "previous_status": ev.previous_status,
                    "new_status": ev.new_status,
                    "event_evidence": ev.evidence,
                }
            )

        for i in range(0, len(event_rows), batch_size):
            chunk_ev = event_rows[i : i + batch_size]
            ev_stmt = (
                pg_insert(PatternLifecycleEvent)
                .values(chunk_ev)
                .on_conflict_do_nothing(constraint="uq_pattern_lifecycle_pat_type_ts")
            )
            self._db.execute(ev_stmt)

        self._db.flush()
        return len(key_to_id)

    def reconstruct_status_as_of(
        self,
        patterns: list[DetectedPattern],
        as_of_timestamp: datetime | None,
    ) -> dict[int, str]:
        """Reconstruct exact knowable confirmation_status at as_of_timestamp (no future outcome leakage)."""
        if as_of_timestamp is None or not patterns:
            return {p.id: p.confirmation_status for p in patterns}

        pids = [p.id for p in patterns]
        ev_rows = list(
            self._db.execute(
                select(PatternLifecycleEvent)
                .where(
                    PatternLifecycleEvent.pattern_id.in_(pids),
                    PatternLifecycleEvent.available_at <= as_of_timestamp,
                )
                .order_by(PatternLifecycleEvent.available_at.asc(), PatternLifecycleEvent.id.asc())
            )
            .scalars()
            .all()
        )
        status_map: dict[int, str] = {p.id: "PENDING_CONFIRMATION" for p in patterns}
        for ev in ev_rows:
            status_map[ev.pattern_id] = ev.new_status
        return status_map
