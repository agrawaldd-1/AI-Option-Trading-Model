import hashlib
import json
import math
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.features import FeatureDefinition, FeatureSet, MarketFeature
from app.services.indicators.registry import REGISTRY


def _safe_decimal(val: Any) -> Decimal | None:
    if val is None:
        return None
    try:
        f = float(val)
        if not math.isfinite(f):
            return None
        return Decimal(str(round(f, 6)))
    except (ValueError, TypeError):
        return None


def _safe_int(val: Any) -> int | None:
    if val is None:
        return None
    try:
        f = float(val)
        if not math.isfinite(f):
            return None
        return int(f)
    except (ValueError, TypeError):
        return None


def _clean_json_dict(row_dict: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for k, v in row_dict.items():
        if v is None:
            continue
        if isinstance(v, float) and not math.isfinite(v):
            continue
        if isinstance(v, (pd.Timestamp, datetime)):
            cleaned[k] = v.isoformat()
        elif isinstance(v, (bool, int, str)):
            cleaned[k] = v
        elif isinstance(v, float):
            cleaned[k] = round(v, 6)
        else:
            try:
                if pd.isna(v):
                    continue
            except (TypeError, ValueError):
                pass
            cleaned[k] = str(v)
    return cleaned


class FeatureRepository:
    """Repository for versioned feature definitions, sets, and computed market_features."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def sync_definitions(self) -> int:
        defs = REGISTRY.list_definitions()
        for d in defs:
            stmt = (
                pg_insert(FeatureDefinition)
                .values(
                    indicator_id=d["indicator_id"],
                    name=d["name"],
                    category=d["category"],
                    version=d["version"],
                    parameters=d["default_params"],
                    warmup_periods=d["warmup_periods"],
                    supported_timeframes=d["supported_timeframes"],
                    output_fields=d["output_fields"],
                    requires_volume=d["requires_volume"],
                )
                .on_conflict_do_update(
                    constraint="uq_feature_def_id_ver",
                    set_={
                        "name": d["name"],
                        "parameters": d["default_params"],
                        "warmup_periods": d["warmup_periods"],
                        "output_fields": d["output_fields"],
                    },
                )
            )
            self._db.execute(stmt)
        self._db.commit()
        return len(defs)

    def ensure_feature_set(
        self,
        name: str = "phase4_core_v1",
        version: str = "1.0.0",
        config: dict[str, Any] | None = None,
    ) -> FeatureSet:
        cfg = config or {"indicators": [d["indicator_id"] for d in REGISTRY.list_definitions()]}
        param_hash = hashlib.sha256(json.dumps(cfg, sort_keys=True).encode("utf-8")).hexdigest()[:16]
        stmt = (
            pg_insert(FeatureSet)
            .values(name=name, version=version, param_hash=param_hash, config=cfg)
            .on_conflict_do_nothing(constraint="uq_feature_sets_name_ver_hash")
        )
        self._db.execute(stmt)
        self._db.commit()
        return self._db.execute(
            select(FeatureSet).where(
                FeatureSet.name == name,
                FeatureSet.version == version,
                FeatureSet.param_hash == param_hash,
            )
        ).scalar_one()

    def upsert_features(
        self,
        instrument_id: int,
        timeframe: str,
        features_df: pd.DataFrame,
        unavailable_groups: list[str],
        feature_version: str = "1.0.0",
        batch_size: int = 1000,
    ) -> int:
        if features_df.empty:
            return 0

        now_utc = datetime.now(timezone.utc)
        records = features_df.to_dict(orient="records")
        written = 0

        for i in range(0, len(records), batch_size):
            chunk = records[i : i + batch_size]
            rows = []
            for rec in chunk:
                ts = rec["timestamp"].to_pydatetime() if hasattr(rec["timestamp"], "to_pydatetime") else rec["timestamp"]
                c_close = rec["candle_close_time"].to_pydatetime() if hasattr(rec["candle_close_time"], "to_pydatetime") else rec["candle_close_time"]
                avail = rec["available_at"].to_pydatetime() if hasattr(rec["available_at"], "to_pydatetime") else rec["available_at"]

                json_payload = _clean_json_dict(
                    {
                        k: v
                        for k, v in rec.items()
                        if k not in ("timestamp", "candle_close_time", "available_at", "quality_status", "source_version")
                    }
                )
                rows.append(
                    {
                        "instrument_id": instrument_id,
                        "timeframe": timeframe,
                        "timestamp": ts,
                        "candle_close_time": c_close,
                        "available_at": avail,
                        "feature_version": feature_version,
                        "source_dataset_version": str(rec.get("source_version", "v1")),
                        "quality_status": str(rec.get("quality_status", "VALID")),
                        "ema_5": _safe_decimal(rec.get("ema_5")),
                        "ema_21": _safe_decimal(rec.get("ema_21")),
                        "sma_50": _safe_decimal(rec.get("sma_50")),
                        "sma_200": _safe_decimal(rec.get("sma_200")),
                        "adx_14": _safe_decimal(rec.get("adx_14")),
                        "supertrend_direction": _safe_int(rec.get("supertrend_direction")),
                        "rsi_14": _safe_decimal(rec.get("rsi_14")),
                        "macd": _safe_decimal(rec.get("macd")),
                        "macd_hist": _safe_decimal(rec.get("macd_hist")),
                        "atr_14": _safe_decimal(rec.get("atr_14")),
                        "bb_bandwidth": _safe_decimal(rec.get("bb_bandwidth")),
                        "vwap": _safe_decimal(rec.get("vwap")),
                        "features_json": json_payload,
                        "unavailable_features": unavailable_groups,
                        "computed_at": now_utc,
                    }
                )

            stmt = pg_insert(MarketFeature).values(rows)
            stmt = stmt.on_conflict_do_update(
                constraint="uq_market_features_inst_tf_ts_ver",
                set_={
                    "candle_close_time": stmt.excluded.candle_close_time,
                    "available_at": stmt.excluded.available_at,
                    "quality_status": stmt.excluded.quality_status,
                    "ema_5": stmt.excluded.ema_5,
                    "ema_21": stmt.excluded.ema_21,
                    "sma_50": stmt.excluded.sma_50,
                    "sma_200": stmt.excluded.sma_200,
                    "adx_14": stmt.excluded.adx_14,
                    "supertrend_direction": stmt.excluded.supertrend_direction,
                    "rsi_14": stmt.excluded.rsi_14,
                    "macd": stmt.excluded.macd,
                    "macd_hist": stmt.excluded.macd_hist,
                    "atr_14": stmt.excluded.atr_14,
                    "bb_bandwidth": stmt.excluded.bb_bandwidth,
                    "vwap": stmt.excluded.vwap,
                    "features_json": stmt.excluded.features_json,
                    "unavailable_features": stmt.excluded.unavailable_features,
                    "computed_at": stmt.excluded.computed_at,
                },
            )
            self._db.execute(stmt)
            written += len(rows)

        self._db.flush()
        return written
