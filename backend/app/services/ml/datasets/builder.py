import os
import resource
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.ml import (
    MLComputationJob,
    MLDatasetQualityReport,
    MLDatasetSplit,
    MLDatasetVersion,
    MLFeatureDefinition,
)
from app.services.ml.configuration import MLConfig, load_ml_config
from app.services.ml.datasets.export import export_ml_splits_to_parquet
from app.services.ml.datasets.leakage import audit_ml_leakage
from app.services.ml.datasets.quality import (
    audit_ml_dataset_quality,
    compute_split_stability_report,
    compute_train_redundancy_report,
)
from app.services.ml.datasets.splitting import split_chronological_by_sessions
from app.services.ml.feature_registry import build_feature_registry
from app.services.ml.point_in_time import assemble_point_in_time_dataset
from app.services.ml.profiles import validate_research_profile


def _git_commit(override: str | None = None) -> str:
    if override:
        return override
    if os.environ.get("GIT_COMMIT"):
        return os.environ["GIT_COMMIT"]
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    except Exception:
        return "unknown"


def build_and_export_ml_dataset(
    *,
    db: Session,
    research_profile: str = "SPOT_RESEARCH_BASELINE",
    horizon_name: str = "15m",
    config: MLConfig | None = None,
    git_commit: str | None = None,
) -> tuple[MLDatasetVersion, MLComputationJob]:
    """
    Build, validate, split, export to Parquet, and register an immutable Phase 11A ML dataset.
    Rolls back and marks job FAILED if quality or leakage audit fails.
    """
    cfg = config or load_ml_config()
    prof = validate_research_profile(research_profile, cfg)
    horizon = next((h for h in cfg.forecast_horizons if h.name == horizon_name), None)
    if horizon is None:
        raise ValueError(f"Unknown horizon '{horizon_name}'")

    # Sync feature registry definitions
    reg = build_feature_registry(
        include_derivatives=prof.require_derivatives,
        include_directional=prof.require_directional_enrichment,
        schema_version=cfg.feature_schema_version,
    )
    for spec in reg:
        db.execute(
            pg_insert(MLFeatureDefinition)
            .values(
                feature_name=spec.feature_name,
                dtype=spec.dtype,
                source_module=spec.source_module,
                timeframe=spec.timeframe,
                calculation_rule=spec.calculation_rule,
                availability_rule=spec.availability_rule,
                warmup_bars=spec.warmup_bars,
                missing_policy=spec.missing_policy,
                required=spec.required,
                schema_version=spec.schema_version,
            )
            .on_conflict_do_nothing(constraint="uq_ml_feat_name_ver")
        )
    db.commit()

    job = MLComputationJob(
        batch_id=str(uuid.uuid4()),
        job_type="DATASET_BUILD",
        underlying=cfg.underlying,
        research_profile=research_profile,
        horizon_name=horizon_name,
        job_status="RUNNING",
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    t0 = time.perf_counter()
    try:
        df, meta = assemble_point_in_time_dataset(
            db=db,
            config=cfg,
            research_profile=research_profile,
            horizon=horizon,
        )
        req_cols = meta["required_cols"]
        opt_cols = meta["optional_cols"]
        all_feat_cols = req_cols + opt_cols

        quality_rep = audit_ml_dataset_quality(df=df, required_cols=req_cols, optional_cols=opt_cols)
        split_stats: dict[str, int] = {}
        splits = split_chronological_by_sessions(
            df=df,
            policy=cfg.split_policy,
            horizon_bars=horizon.bars,
            stats_out=split_stats,
        )
        leakage_rep = audit_ml_leakage(splits=splits, feature_cols=all_feat_cols)

        split_sum = sum(len(s) for s in splits.values())
        reconciled = (
            meta["total_source_rows"] == meta["accepted_rows"] + meta["rejected_rows"]
            and meta["accepted_rows"] == split_sum + split_stats.get("purge_exclusions", 0) + split_stats.get("embargo_exclusions", 0)
        )
        quality_rep["reconciliation_passed"] = reconciled
        quality_rep["purge_exclusions"] = split_stats.get("purge_exclusions", 0)
        quality_rep["embargo_exclusions"] = split_stats.get("embargo_exclusions", 0)
        quality_rep["split_stability"] = compute_split_stability_report(splits=splits, feature_cols=all_feat_cols)
        quality_rep["train_redundancy"] = compute_train_redundancy_report(
            train_df=splits.get("train", df.iloc[0:0]),
            feature_cols=all_feat_cols,
        )

        if quality_rep["quality_status"] != "PASSED" or leakage_rep["leakage_status"] != "PASSED" or not reconciled:
            raise RuntimeError(f"ML dataset validation failed: quality={quality_rep}, leakage={leakage_rep}")

        if prof.require_derivatives and prof.require_directional_enrichment:
            prof_slug = "derivatives_directional"
        elif prof.require_derivatives:
            prof_slug = "derivatives"
        elif prof.require_directional_enrichment:
            prof_slug = "spot_directional"
        else:
            prof_slug = "spot"
        export_dir = Path(cfg.resource_limits.export_root_dir) / cfg.dataset_version / horizon.name / f"{prof_slug}_{meta['content_hash'][:8]}"
        dataset_uid = f"{cfg.dataset_version}_{horizon.name}_{prof_slug}_{meta['content_hash'][:10]}"

        split_manifest: dict[str, Any] = {}
        for sname, sdf in splits.items():
            split_manifest[sname] = {
                "rows": int(len(sdf)),
                "start": sdf["decision_timestamp"].min().isoformat() if not sdf.empty else None,
                "end": sdf["decision_timestamp"].max().isoformat() if not sdf.empty else None,
                "class_distribution": {str(k): int(v) for k, v in sdf["movement_label"].value_counts().to_dict().items()} if not sdf.empty else {},
            }

        dataset_manifest = {
            "dataset_uid": dataset_uid,
            "dataset_version": cfg.dataset_version,
            "holdout_status": "INDEPENDENT_HOLDOUT_PENDING",
            "holdout_note": "Test split (through 2026-11-09) has been previously examined; independent holdout requires untouched chronological data after 2026-11-09.",
            "underlying": cfg.underlying,
            "research_profile": research_profile,
            "horizon_name": horizon.name,
            "horizon_bars": horizon.bars,
            "horizon_minutes": horizon.minutes,
            "neutral_band_method": horizon.neutral_band_method,
            "neutral_threshold_pct": horizon.neutral_threshold_pct,
            "feature_schema_version": cfg.feature_schema_version,
            "label_schema_version": cfg.label_schema_version,
            "upstream_versions": cfg.upstream_versions.model_dump(),
            "source_dataset_identities": meta["source_dataset_identities"],
            "coverage_start": df["decision_timestamp"].min().isoformat() if not df.empty else None,
            "coverage_end": df["decision_timestamp"].max().isoformat() if not df.empty else None,
            "total_source_rows": meta["total_source_rows"],
            "accepted_rows": meta["accepted_rows"],
            "rejected_rows": meta["rejected_rows"],
            "rejection_reasons": meta["rejection_reasons"],
            "feature_count": meta["feature_count"],
            "feature_list": all_feat_cols,
            "content_hash": meta["content_hash"],
            "configuration_hash": cfg.config_hash,
            "git_commit": _git_commit(git_commit),
        }
        feature_schema_json = [
            {
                "feature_name": s.feature_name,
                "dtype": s.dtype,
                "source_module": s.source_module,
                "timeframe": s.timeframe,
                "warmup_bars": s.warmup_bars,
                "missing_policy": s.missing_policy,
                "required": s.required,
            }
            for s in reg
        ]
        label_schema_json = {
            "label_schema_version": cfg.label_schema_version,
            "target_column": "movement_label",
            "classes": ["UP", "DOWN", "SIDEWAYS"],
            "forward_return_column": "forward_return",
            "neutral_band_method": horizon.neutral_band_method,
            "neutral_threshold_pct": horizon.neutral_threshold_pct,
            "auxiliary_targets": ["mfe", "mae", "future_range_pct"],
        }

        split_files = export_ml_splits_to_parquet(
            export_dir=export_dir,
            splits=splits,
            feature_schema=feature_schema_json,
            label_schema=label_schema_json,
            dataset_manifest=dataset_manifest,
            split_manifest=split_manifest,
            quality_report=quality_rep,
            leakage_report=leakage_rep,
        )

        ds_row = MLDatasetVersion(
            dataset_uid=dataset_uid,
            dataset_version=cfg.dataset_version,
            underlying=cfg.underlying,
            research_profile=research_profile,
            horizon_name=horizon.name,
            feature_schema_version=cfg.feature_schema_version,
            label_schema_version=cfg.label_schema_version,
            content_hash=meta["content_hash"],
            configuration_hash=cfg.config_hash,
            total_source_rows=meta["total_source_rows"],
            accepted_rows=meta["accepted_rows"],
            rejected_rows=meta["rejected_rows"],
            feature_count=meta["feature_count"],
            coverage_start=df["decision_timestamp"].min().to_pydatetime() if not df.empty else None,
            coverage_end=df["decision_timestamp"].max().to_pydatetime() if not df.empty else None,
            export_dir=str(export_dir),
            manifest_json=dataset_manifest,
        )
        db.add(ds_row)
        db.flush()

        for sname, sinfo in split_files.items():
            sm = split_manifest[sname]
            db.add(
                MLDatasetSplit(
                    dataset_id=ds_row.id,
                    split_name=sname,
                    row_count=sinfo["rows"],
                    start_timestamp=datetime.fromisoformat(sm["start"]) if sm["start"] else None,
                    end_timestamp=datetime.fromisoformat(sm["end"]) if sm["end"] else None,
                    class_distribution_json=sm["class_distribution"],
                    parquet_path=sinfo["path"],
                    sha256=sinfo["sha256"],
                )
            )

        db.add(
            MLDatasetQualityReport(
                dataset_id=ds_row.id,
                quality_status=quality_rep["quality_status"],
                leakage_status=leakage_rep["leakage_status"],
                report_json=quality_rep,
                leakage_report_json=leakage_rep,
            )
        )

        dur = time.perf_counter() - t0
        peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
        job.job_status = "COMPLETED"
        job.processed_rows = meta["total_source_rows"]
        job.accepted_rows = meta["accepted_rows"]
        job.rejected_rows = meta["rejected_rows"]
        job.duration_sec = round(dur, 4)
        job.peak_memory_mb = round(peak_mb, 2)
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(ds_row)
        db.refresh(job)
        return ds_row, job
    except Exception as exc:
        db.rollback()
        job.job_status = "FAILED"
        job.error_details = str(exc)
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        raise
