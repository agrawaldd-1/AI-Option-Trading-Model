from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.market_structure import (
    MarketStructureEvent,
    MarketZone,
    MarketZoneEvent,
    StructureStateSnapshot,
    SwingPoint,
)
from app.models.setups import DetectedSetup, SetupDefinitionModel, SetupLifecycleEvent
from app.services.intraday_setups.base import SetupDetectionResult, SetupLifecycleEventRecord
from app.services.intraday_setups.configuration import IntradaySetupsConfig
from app.services.intraday_setups.registry import SETUP_REGISTRY
from app.services.market_structure.configuration import MarketStructureConfig
from app.services.market_structure.engine import MarketStructureResult


def _dec(v: float | None) -> Decimal | None:
    return Decimal(str(round(v, 6))) if v is not None else None


class Phase6Repository:
    """Idempotent persistence and point-in-time reconstruction for Phase 6."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def sync_setup_definitions(self, config: IntradaySetupsConfig) -> dict[str, int]:
        cfg_hash = config.config_hash
        for name, rule in config.setups.items():
            defn = SETUP_REGISTRY.get_definition(name)
            stmt = (
                pg_insert(SetupDefinitionModel)
                .values(
                    setup_name=defn.setup_name,
                    setup_group=defn.setup_group,
                    directional_hypothesis=defn.directional_hypothesis,
                    required_regime=defn.required_regime,
                    version=config.version,
                    configuration_json=rule.model_dump(mode="json"),
                    configuration_hash=cfg_hash,
                    enabled=rule.enabled,
                )
                .on_conflict_do_nothing(constraint="uq_setup_def_name_ver_hash")
            )
            self._db.execute(stmt)
        self._db.commit()

        rows = self._db.execute(
            select(SetupDefinitionModel.setup_name, SetupDefinitionModel.id).where(
                SetupDefinitionModel.version == config.version,
                SetupDefinitionModel.configuration_hash == cfg_hash,
            )
        ).all()
        return {r[0]: int(r[1]) for r in rows}

    def persist_market_structure(
        self,
        instrument_id: int,
        timeframe: str,
        res: MarketStructureResult,
        cfg: MarketStructureConfig,
        dataset_version: str,
        batch_size: int = 1000,
    ) -> dict[str, int]:
        cfg_hash = cfg.config_hash
        swing_id_map: dict[str, int] = {}

        for i in range(0, len(res.swings), batch_size):
            chunk = res.swings[i : i + batch_size]
            rows = [
                {
                    "instrument_id": instrument_id,
                    "timeframe": timeframe,
                    "swing_type": s.swing_type,
                    "price": _dec(s.price),
                    "pivot_timestamp": s.pivot_timestamp,
                    "confirmation_timestamp": s.confirmation_timestamp,
                    "available_at": s.available_at,
                    "prominence_atr": s.prominence_atr,
                    "structure_label": s.structure_label,
                    "is_protected": s.is_protected,
                    "structure_version": cfg.version,
                    "feature_version": cfg.source_versions.features,
                    "configuration_hash": cfg_hash,
                    "dataset_version": dataset_version,
                    "evidence_json": s.evidence,
                }
                for s in chunk
            ]
            stmt = (
                pg_insert(SwingPoint)
                .values(rows)
                .on_conflict_do_update(
                    constraint="uq_swing_points_identity",
                    set_={"structure_label": pg_insert(SwingPoint).excluded.structure_label},
                )
                .returning(SwingPoint.id, SwingPoint.swing_type, SwingPoint.pivot_timestamp)
            )
            for sid, stype, pts in self._db.execute(stmt).all():
                swing_id_map[f"{'SH' if stype == 'SWING_HIGH' else 'SL'}:{timeframe}:{pts.isoformat()}"] = int(sid)

        for i in range(0, len(res.events), batch_size):
            chunk_ev = res.events[i : i + batch_size]
            rows = [
                {
                    "instrument_id": instrument_id,
                    "timeframe": timeframe,
                    "event_type": e.event_type,
                    "direction": e.direction,
                    "origin_timestamp": e.origin_timestamp,
                    "detected_at": e.detected_at,
                    "confirmed_at": e.confirmed_at,
                    "available_at": e.available_at,
                    "reference_level": _dec(e.reference_level),
                    "break_price": _dec(e.break_price),
                    "reference_swing_id": swing_id_map.get(e.reference_swing_uid or ""),
                    "prior_structure": e.prior_structure,
                    "resulting_structure": e.resulting_structure,
                    "status": e.status,
                    "breach_depth": e.breach_depth,
                    "rejection_strength": e.rejection_strength,
                    "sweep_kind": e.sweep_kind,
                    "feature_version": cfg.source_versions.features,
                    "structure_version": cfg.version,
                    "configuration_hash": cfg_hash,
                    "dataset_version": dataset_version,
                    "confidence_probability": None,
                    "data_quality": "VALID",
                    "evidence_json": e.evidence,
                }
                for e in chunk_ev
            ]
            self._db.execute(
                pg_insert(MarketStructureEvent).values(rows).on_conflict_do_nothing(constraint="uq_ms_events_identity")
            )

        zone_id_map: dict[str, int] = {}
        for i in range(0, len(res.zones), batch_size):
            chunk_z = res.zones[i : i + batch_size]
            rows = [
                {
                    "instrument_id": instrument_id,
                    "timeframe": timeframe,
                    "zone_type": z.zone_type,
                    "direction": z.direction,
                    "zone_high": _dec(z.zone_high),
                    "zone_low": _dec(z.zone_low),
                    "invalidation_level": _dec(z.invalidation_level),
                    "origin_start_timestamp": z.origin_start_timestamp,
                    "origin_end_timestamp": z.origin_end_timestamp,
                    "detected_at": z.detected_at,
                    "confirmed_at": z.confirmed_at,
                    "available_at": z.available_at,
                    "status": z.status,
                    "displacement_atr": z.displacement_atr,
                    "gap_points": z.gap_points,
                    "gap_atr": z.gap_atr,
                    "fill_percentage": z.fill_percentage,
                    "unfilled_high": _dec(z.unfilled_high),
                    "unfilled_low": _dec(z.unfilled_low),
                    "touch_count": z.touch_count,
                    "first_touch_at": z.first_touch_at,
                    "last_touch_at": z.last_touch_at,
                    "invalidated_at": z.invalidated_at,
                    "expired_at": z.expired_at,
                    "structure_version": cfg.version,
                    "configuration_hash": cfg_hash,
                    "dataset_version": dataset_version,
                    "evidence_json": z.evidence,
                }
                for z in chunk_z
            ]
            stmt = (
                pg_insert(MarketZone)
                .values(rows)
                .on_conflict_do_update(
                    constraint="uq_market_zones_identity",
                    set_={
                        "status": pg_insert(MarketZone).excluded.status,
                        "fill_percentage": pg_insert(MarketZone).excluded.fill_percentage,
                        "unfilled_high": pg_insert(MarketZone).excluded.unfilled_high,
                        "unfilled_low": pg_insert(MarketZone).excluded.unfilled_low,
                        "touch_count": pg_insert(MarketZone).excluded.touch_count,
                        "last_touch_at": pg_insert(MarketZone).excluded.last_touch_at,
                        "invalidated_at": pg_insert(MarketZone).excluded.invalidated_at,
                        "expired_at": pg_insert(MarketZone).excluded.expired_at,
                    },
                )
                .returning(MarketZone.id, MarketZone.zone_type, MarketZone.origin_start_timestamp, MarketZone.detected_at)
            )
            for zid, zt, ost, det in self._db.execute(stmt).all():
                for z in chunk_z:
                    if z.zone_type == zt and z.origin_start_timestamp == ost and z.detected_at == det:
                        zone_id_map[z.uid] = int(zid)
                        break

        zev_rows = [
            {
                "zone_id": zone_id_map[ze.zone_uid],
                "event_type": ze.event_type,
                "event_timestamp": ze.event_timestamp,
                "available_at": ze.available_at,
                "previous_status": ze.previous_status,
                "new_status": ze.new_status,
                "fill_percentage": ze.fill_percentage,
                "event_evidence": ze.evidence,
            }
            for ze in res.zone_events
            if ze.zone_uid in zone_id_map
        ]
        for i in range(0, len(zev_rows), batch_size):
            self._db.execute(
                pg_insert(MarketZoneEvent)
                .values(zev_rows[i : i + batch_size])
                .on_conflict_do_nothing(constraint="uq_market_zone_events_identity")
            )

        for i in range(0, len(res.snapshots), batch_size):
            chunk_sn = res.snapshots[i : i + batch_size]
            rows = [
                {
                    "instrument_id": instrument_id,
                    "timeframe": timeframe,
                    "timestamp": s.timestamp,
                    "available_at": s.available_at,
                    "structure_state": s.structure_state,
                    "last_swing_high": _dec(s.last_swing_high),
                    "last_swing_low": _dec(s.last_swing_low),
                    "protected_high": _dec(s.protected_high),
                    "protected_low": _dec(s.protected_low),
                    "premium_discount_zone": s.premium_discount_zone,
                    "range_high": _dec(s.range_high),
                    "range_low": _dec(s.range_low),
                    "range_midpoint": _dec(s.range_midpoint),
                    "range_available_at": s.range_available_at,
                    "structure_version": cfg.version,
                    "configuration_hash": cfg_hash,
                    "dataset_version": dataset_version,
                }
                for s in chunk_sn
            ]
            self._db.execute(
                pg_insert(StructureStateSnapshot)
                .values(rows)
                .on_conflict_do_nothing(constraint="uq_structure_snapshots_identity")
            )

        self._db.flush()
        return {
            "swings": len(res.swings),
            "events": len(res.events),
            "zones": len(res.zones),
        }

    def persist_setups(
        self,
        instrument_id: int,
        timeframe: str,
        setups: list[SetupDetectionResult],
        events: list[SetupLifecycleEventRecord],
        def_id_map: dict[str, int],
        dataset_version: str,
        batch_size: int = 1000,
    ) -> int:
        if not setups:
            return 0
        key_to_id: dict[tuple[str, datetime], int] = {}
        for i in range(0, len(setups), batch_size):
            chunk = setups[i : i + batch_size]
            rows = [
                {
                    "instrument_id": instrument_id,
                    "timeframe": timeframe,
                    "setup_definition_id": def_id_map[s.setup_name],
                    "setup_name": s.setup_name,
                    "setup_version": s.setup_version,
                    "direction": s.direction,
                    "detected_at": s.detected_at,
                    "confirmed_at": s.confirmed_at,
                    "invalidated_at": s.invalidated_at,
                    "expired_at": s.expired_at,
                    "available_at": s.available_at,
                    "status": s.status,
                    "reference_level": _dec(s.reference_level),
                    "confirmation_level": _dec(s.confirmation_level),
                    "invalidation_level": _dec(s.invalidation_level),
                    "higher_timeframe_context": s.higher_timeframe_context,
                    "related_pattern_ids_json": s.related_pattern_ids,
                    "related_structure_event_ids_json": s.related_structure_event_ids,
                    "related_zone_ids_json": s.related_zone_ids,
                    "feature_version": s.feature_version,
                    "configuration_hash": s.configuration_hash,
                    "dataset_version": dataset_version,
                    "confidence_probability": None,
                    "data_quality": s.data_quality,
                    "evidence_json": s.evidence,
                    "unavailable_reasons_json": s.unavailable_reasons,
                }
                for s in chunk
            ]
            stmt = (
                pg_insert(DetectedSetup)
                .values(rows)
                .on_conflict_do_update(
                    constraint="uq_detected_setups_identity",
                    set_={
                        "status": pg_insert(DetectedSetup).excluded.status,
                        "confirmed_at": pg_insert(DetectedSetup).excluded.confirmed_at,
                        "invalidated_at": pg_insert(DetectedSetup).excluded.invalidated_at,
                        "expired_at": pg_insert(DetectedSetup).excluded.expired_at,
                        "evidence_json": pg_insert(DetectedSetup).excluded.evidence_json,
                    },
                )
                .returning(DetectedSetup.id, DetectedSetup.setup_name, DetectedSetup.detected_at)
            )
            for sid, sname, det_ts in self._db.execute(stmt).all():
                key_to_id[(sname, det_ts)] = int(sid)

        ev_rows = [
            {
                "setup_id": key_to_id[ev.setup_key],
                "event_type": ev.event_type,
                "event_timestamp": ev.event_timestamp,
                "available_at": ev.available_at,
                "previous_status": ev.previous_status,
                "new_status": ev.new_status,
                "event_evidence": ev.evidence,
            }
            for ev in events
            if ev.setup_key in key_to_id
        ]
        for i in range(0, len(ev_rows), batch_size):
            self._db.execute(
                pg_insert(SetupLifecycleEvent)
                .values(ev_rows[i : i + batch_size])
                .on_conflict_do_nothing(constraint="uq_setup_lifecycle_identity")
            )
        self._db.flush()
        return len(key_to_id)

    def reconstruct_setup_status_as_of(
        self,
        setups: list[DetectedSetup],
        as_of_timestamp: datetime | None,
    ) -> dict[int, str]:
        if as_of_timestamp is None or not setups:
            return {s.id: s.status for s in setups}
        sids = [s.id for s in setups]
        ev_rows = list(
            self._db.execute(
                select(SetupLifecycleEvent)
                .where(
                    SetupLifecycleEvent.setup_id.in_(sids),
                    SetupLifecycleEvent.available_at <= as_of_timestamp,
                )
                .order_by(SetupLifecycleEvent.available_at.asc(), SetupLifecycleEvent.id.asc())
            )
            .scalars()
            .all()
        )
        out = {s.id: "PENDING_CONFIRMATION" if s.status != "UNAVAILABLE" else "UNAVAILABLE" for s in setups}
        for ev in ev_rows:
            out[ev.setup_id] = ev.new_status
        return out

    def reconstruct_zone_as_of(
        self,
        zones: list[MarketZone],
        as_of_timestamp: datetime | None,
    ) -> dict[int, tuple[str, float, int]]:
        if as_of_timestamp is None or not zones:
            return {z.id: (z.status, float(z.fill_percentage), int(z.touch_count)) for z in zones}
        zids = [z.id for z in zones]
        ev_rows = list(
            self._db.execute(
                select(MarketZoneEvent)
                .where(
                    MarketZoneEvent.zone_id.in_(zids),
                    MarketZoneEvent.available_at <= as_of_timestamp,
                )
                .order_by(MarketZoneEvent.available_at.asc(), MarketZoneEvent.id.asc())
            )
            .scalars()
            .all()
        )
        out: dict[int, list[Any]] = {z.id: ["ACTIVE", 0.0, 0] for z in zones}
        for ev in ev_rows:
            entry = out[ev.zone_id]
            entry[0] = ev.new_status
            entry[1] = float(ev.fill_percentage)
            if ev.event_type in ("TESTED", "TOUCHED", "PARTIALLY_FILLED", "FILLED"):
                entry[2] += 1
        return {zid: (v[0], v[1], v[2]) for zid, v in out.items()}
