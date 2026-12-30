from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.ml import ModelVersion
from app.services.monitoring.telemetry import get_db_storage_telemetry
from app.services.notifications.telegram import get_telegram_notifier

CLOUD_WARMUP_LIMITS: dict[str, int] = {
    "5m": 800,
    "15m": 1000,
    "1h": 300,
    "1d": 250,
}

CLOUD_BOOTSTRAP_SYMBOLS: tuple[str, ...] = (
    "NSE:NIFTY50-INDEX",
    "NSE:INDIAVIX",
)


def bootstrap_cloud_operational_db(
    source_db: Session,
    target_db: Session,
    *,
    limits: dict[str, int] | None = None,
) -> dict[str, Any]:
    """
    Idempotently copy only the required operational warm-up candles, index instruments,
    and registered model metadata from LOCAL_RESEARCH into an isolated CLOUD_OPERATIONAL DB.
    Never modifies or deletes from source_db.
    """
    tf_limits = limits or CLOUD_WARMUP_LIMITS
    copied_instruments = 0
    copied_candles = 0
    copied_models = 0

    sym_to_target_id: dict[str, int] = {}
    for sym in CLOUD_BOOTSTRAP_SYMBOLS:
        src_inst = source_db.execute(select(Instrument).where(Instrument.symbol == sym).limit(1)).scalar_one_or_none()
        if src_inst is None:
            continue
        tgt_inst = target_db.execute(select(Instrument).where(Instrument.symbol == sym).limit(1)).scalar_one_or_none()
        if tgt_inst is None:
            tgt_inst = Instrument(
                provider=src_inst.provider,
                provider_instrument_id=src_inst.provider_instrument_id,
                exchange=src_inst.exchange,
                underlying=src_inst.underlying,
                symbol=src_inst.symbol,
                instrument_type=src_inst.instrument_type,
                expiry_date=src_inst.expiry_date,
                strike_price=src_inst.strike_price,
                option_type=src_inst.option_type,
                lot_size=src_inst.lot_size,
                tick_size=src_inst.tick_size,
                metadata_source=src_inst.metadata_source,
            )
            target_db.add(tgt_inst)
            target_db.flush()
            copied_instruments += 1
        sym_to_target_id[sym] = tgt_inst.id

        for tf, max_rows in tf_limits.items():
            rows = list(
                source_db.execute(
                    select(MarketCandle)
                    .where(
                        MarketCandle.instrument_id == src_inst.id,
                        MarketCandle.timeframe == tf,
                        MarketCandle.quality_status == "VALID",
                    )
                    .order_by(MarketCandle.timestamp.desc())
                    .limit(max_rows)
                ).scalars().all()
            )
            payloads = [
                {
                    "instrument_id": tgt_inst.id,
                    "timeframe": c.timeframe,
                    "timestamp": c.timestamp,
                    "available_at": c.available_at,
                    "open": c.open,
                    "high": c.high,
                    "low": c.low,
                    "close": c.close,
                    "volume": c.volume,
                    "open_interest": c.open_interest,
                    "provider": c.provider,
                    "source_version": c.source_version,
                    "quality_status": c.quality_status,
                }
                for c in reversed(rows)
            ]
            for i in range(0, len(payloads), 500):
                batch = payloads[i : i + 500]
                stmt = (
                    pg_insert(MarketCandle)
                    .values(batch)
                    .on_conflict_do_nothing(constraint="uq_market_candles_inst_tf_ts_prov")
                    .returning(MarketCandle.id)
                )
                copied_candles += len(target_db.execute(stmt).scalars().all())

    # Copy approved frozen ML model metadata
    models = list(
        source_db.execute(
            select(ModelVersion).where(ModelVersion.model_uid.like("full_99_baseline_control_binary_lr_%"))
        ).scalars().all()
    )
    for m in models:
        existing_m = target_db.execute(select(ModelVersion).where(ModelVersion.model_uid == m.model_uid)).scalar_one_or_none()
        if existing_m is None:
            target_db.add(
                ModelVersion(
                    model_uid=m.model_uid,
                    model_family=m.model_family,
                    model_version=m.model_version,
                    experiment_id=None,
                    dataset_uid=m.dataset_uid,
                    dataset_hash=m.dataset_hash,
                    feature_schema_version=m.feature_schema_version,
                    label_schema_version=m.label_schema_version,
                    horizon_name=m.horizon_name,
                    hyperparameters_json=m.hyperparameters_json,
                    library_versions_json=m.library_versions_json,
                    artifact_path=m.artifact_path,
                    artifact_checksum=m.artifact_checksum,
                    calibration_status=m.calibration_status,
                    evaluation_status=m.evaluation_status,
                    approval_status=m.approval_status,
                )
            )
            copied_models += 1

    target_db.commit()
    return {
        "copied_instruments": copied_instruments,
        "copied_candles": copied_candles,
        "copied_models": copied_models,
        "warmup_limits": dict(tf_limits),
    }


def check_db_capacity_guard(db: Session, settings: Settings | None = None, *, size_mb_override: float | None = None) -> dict[str, Any]:
    """Fail-closed database capacity guard: warns before exhaustion and blocks non-essential writes at critical."""
    s = settings or get_settings()
    if size_mb_override is not None:
        size_mb = float(size_mb_override)
    else:
        tel = get_db_storage_telemetry(db)
        size_mb = float(tel["db_size_mb"]) if tel.get("ok") and tel.get("db_size_mb") is not None else 0.0

    if size_mb >= s.DB_STORAGE_CRITICAL_MB:
        get_telegram_notifier().notify_event(
            "DB_CAPACITY_WARNING",
            {"severity": "CRITICAL", "db_size_mb": size_mb, "limit_mb": s.DB_STORAGE_CRITICAL_MB, "action": "FAIL_CLOSED"},
            dedup_key="DB_CAPACITY_CRITICAL",
        )
        return {"status": "CRITICAL", "allow_writes": False, "db_size_mb": size_mb, "critical_mb": s.DB_STORAGE_CRITICAL_MB}
    if size_mb >= s.DB_STORAGE_WARN_MB:
        get_telegram_notifier().notify_event(
            "DB_CAPACITY_WARNING",
            {"severity": "WARNING", "db_size_mb": size_mb, "warn_mb": s.DB_STORAGE_WARN_MB},
            dedup_key="DB_CAPACITY_WARNING",
        )
        return {"status": "WARNING", "allow_writes": True, "db_size_mb": size_mb, "warn_mb": s.DB_STORAGE_WARN_MB}
    return {"status": "OK", "allow_writes": True, "db_size_mb": size_mb}
