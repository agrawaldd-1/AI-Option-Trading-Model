from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal, get_db
from app.models.ml import (
    MLComputationJob,
    MLDatasetQualityReport,
    MLDatasetSplit,
    MLDatasetVersion,
    MLExperiment,
    MLFeatureDefinition,
    MLModelEvaluation,
    MLResearchDecisionLog,
    ModelPrediction,
    ModelVersion,
)
from app.services.ml.configuration import load_ml_config
from app.services.ml.datasets.builder import build_and_export_ml_dataset
from app.services.ml.feature_registry import build_feature_registry
from app.services.ml.frozen_policy import check_independent_holdout_readiness, load_frozen_research_policy
from app.services.ml.inference import (
    build_latest_point_in_time_feature_vector,
    evaluate_frozen_research_decision,
    predict_research_probabilities,
    run_authoritative_frozen_decision,
)
from app.services.ml.monitoring import get_latest_monitoring_status

router = APIRouter(prefix="/ml", tags=["Machine Learning Pipeline"])


class MLDatasetBuildRequest(BaseModel):
    research_profile: str = "SPOT_RESEARCH_BASELINE"
    horizon_name: str = "15m"


def _bg_build_dataset(req: MLDatasetBuildRequest) -> None:
    db = SessionLocal()
    try:
        build_and_export_ml_dataset(
            db=db,
            research_profile=req.research_profile,
            horizon_name=req.horizon_name,
        )
    except Exception:
        pass
    finally:
        db.close()


@router.get("/status")
def get_ml_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    cfg = load_ml_config()
    ds_count = len(list(db.execute(select(MLDatasetVersion.id)).all()))
    model_count = len(list(db.execute(select(ModelVersion.id)).all()))
    research_cand_count = len(
        list(
            db.execute(
                select(ModelVersion.id).where(
                    ModelVersion.approval_status.in_(("RESEARCH_CANDIDATE", "APPROVED_FOR_RESEARCH"))
                )
            ).all()
        )
    )
    approved = db.execute(
        select(ModelVersion)
        .where(ModelVersion.model_uid.startswith("full_99_baseline_control_binary_lr_"))
        .order_by(ModelVersion.id.asc())
        .limit(1)
    ).scalar_one_or_none() or db.execute(
        select(ModelVersion)
        .where(ModelVersion.approval_status.in_(("APPROVED_FOR_RESEARCH", "RESEARCH_CANDIDATE")))
        .order_by(ModelVersion.id.asc())
        .limit(1)
    ).scalar_one_or_none()
    parity_eval = (
        db.execute(
            select(MLModelEvaluation)
            .where(MLModelEvaluation.model_id == approved.id, MLModelEvaluation.split_name == "parity_11c2")
            .limit(1)
        ).scalar_one_or_none()
        if approved
        else None
    )
    oof_eval = (
        db.execute(
            select(MLModelEvaluation)
            .where(MLModelEvaluation.model_id == approved.id, MLModelEvaluation.split_name == "oof_strat_11c2")
            .limit(1)
        ).scalar_one_or_none()
        if approved
        else None
    )
    frozen_policy = load_frozen_research_policy()
    holdout_readiness = check_independent_holdout_readiness(db, frozen_policy)
    return {
        "ml_pipeline_version": cfg.version,
        "dataset_version": cfg.dataset_version,
        "feature_schema_version": cfg.feature_schema_version,
        "label_schema_version": cfg.label_schema_version,
        "model_status": approved.approval_status if approved else "NOT_TRAINED",
        "primary_model_uid": approved.model_uid if approved else None,
        "datasets_built": ds_count,
        "models_registered": model_count,
        "research_candidates_count": research_cand_count,
        "production_approved": False,
        "holdout_status": holdout_readiness["holdout_status"],
        "holdout_readiness": holdout_readiness,
        "frozen_policy": {
            "policy_version": frozen_policy["policy_version"],
            "model_uid": frozen_policy["primary_candidate"]["model_uid"],
            "raw_artifact_checksum": frozen_policy["primary_candidate"]["raw_artifact_checksum"],
            "calibrated_artifact_checksum": frozen_policy["primary_candidate"]["calibrated_artifact_checksum"],
            "operating_point": frozen_policy["operating_point"],
        },
        "parity_11c2": parity_eval.metrics_json if parity_eval else None,
        "oof_strategy_11c2": oof_eval.metrics_json if oof_eval else None,
        "live_trading_enabled": False,
        "execution_authorized": False,
    }


@router.get("/features")
def get_ml_features(include_derivatives: bool = False) -> dict[str, Any]:
    cfg = load_ml_config()
    specs = build_feature_registry(include_derivatives=include_derivatives, schema_version=cfg.feature_schema_version)
    return {
        "schema_version": cfg.feature_schema_version,
        "count": len(specs),
        "items": [
            {
                "feature_name": s.feature_name,
                "dtype": s.dtype,
                "source_module": s.source_module,
                "timeframe": s.timeframe,
                "warmup_bars": s.warmup_bars,
                "missing_policy": s.missing_policy,
                "required": s.required,
            }
            for s in specs
        ],
    }


@router.get("/profiles")
def get_ml_profiles() -> dict[str, Any]:
    cfg = load_ml_config()
    return {
        "items": [
            {"profile_name": k, **v.model_dump()}
            for k, v in cfg.research_profiles.items()
        ]
    }


@router.post("/datasets/build", status_code=202)
def build_ml_dataset_endpoint(req: MLDatasetBuildRequest, background_tasks: BackgroundTasks) -> dict[str, Any]:
    cfg = load_ml_config()
    if req.research_profile not in cfg.research_profiles or not cfg.research_profiles[req.research_profile].enabled:
        raise HTTPException(status_code=400, detail=f"Research profile '{req.research_profile}' is unavailable.")
    background_tasks.add_task(_bg_build_dataset, req)
    return {"status": "ACCEPTED", "research_profile": req.research_profile, "horizon_name": req.horizon_name}


@router.get("/datasets")
def list_ml_datasets(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(MLDatasetVersion).order_by(MLDatasetVersion.id.desc()).limit(50)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "dataset_uid": r.dataset_uid,
                "dataset_version": r.dataset_version,
                "research_profile": r.research_profile,
                "horizon_name": r.horizon_name,
                "total_source_rows": r.total_source_rows,
                "accepted_rows": r.accepted_rows,
                "rejected_rows": r.rejected_rows,
                "feature_count": r.feature_count,
                "content_hash": r.content_hash,
                "coverage_start": r.coverage_start.isoformat() if r.coverage_start else None,
                "coverage_end": r.coverage_end.isoformat() if r.coverage_end else None,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
    }


@router.get("/datasets/{dataset_id}")
def get_ml_dataset_detail(dataset_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    ds = db.get(MLDatasetVersion, dataset_id)
    if ds is None:
        raise HTTPException(status_code=404, detail="ML dataset not found.")
    splits = list(db.execute(select(MLDatasetSplit).where(MLDatasetSplit.dataset_id == ds.id)).scalars().all())
    return {
        "id": ds.id,
        "dataset_uid": ds.dataset_uid,
        "research_profile": ds.research_profile,
        "horizon_name": ds.horizon_name,
        "manifest": ds.manifest_json,
        "splits": [
            {
                "split_name": s.split_name,
                "row_count": s.row_count,
                "start_timestamp": s.start_timestamp.isoformat() if s.start_timestamp else None,
                "end_timestamp": s.end_timestamp.isoformat() if s.end_timestamp else None,
                "class_distribution": s.class_distribution_json,
                "sha256": s.sha256,
            }
            for s in splits
        ],
    }


@router.get("/datasets/{dataset_id}/quality")
def get_ml_dataset_quality(dataset_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    rep = db.execute(
        select(MLDatasetQualityReport).where(MLDatasetQualityReport.dataset_id == dataset_id).order_by(MLDatasetQualityReport.id.desc()).limit(1)
    ).scalar_one_or_none()
    if rep is None:
        raise HTTPException(status_code=404, detail="Quality report not found.")
    return {
        "dataset_id": dataset_id,
        "quality_status": rep.quality_status,
        "leakage_status": rep.leakage_status,
        "quality_report": rep.report_json,
        "leakage_report": rep.leakage_report_json,
    }


@router.get("/datasets/{dataset_id}/export")
def get_ml_dataset_export_manifest(dataset_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    ds = db.get(MLDatasetVersion, dataset_id)
    if ds is None:
        raise HTTPException(status_code=404, detail="ML dataset not found.")
    splits = list(db.execute(select(MLDatasetSplit).where(MLDatasetSplit.dataset_id == ds.id)).scalars().all())
    return {
        "dataset_uid": ds.dataset_uid,
        "content_hash": ds.content_hash,
        "splits": [{"split_name": s.split_name, "row_count": s.row_count, "sha256": s.sha256} for s in splits],
    }


@router.get("/jobs")
def list_ml_jobs(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(MLComputationJob).order_by(MLComputationJob.id.desc()).limit(25)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": j.id,
                "batch_id": j.batch_id,
                "job_type": j.job_type,
                "research_profile": j.research_profile,
                "horizon_name": j.horizon_name,
                "status": j.job_status,
                "processed_rows": j.processed_rows,
                "accepted_rows": j.accepted_rows,
                "rejected_rows": j.rejected_rows,
                "duration_sec": j.duration_sec,
                "peak_memory_mb": j.peak_memory_mb,
            }
            for j in rows
        ],
    }


@router.get("/jobs/{job_id}")
def get_ml_job(job_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    j = db.get(MLComputationJob, job_id)
    if j is None:
        raise HTTPException(status_code=404, detail="ML job not found.")
    return {"id": j.id, "status": j.job_status, "error_details": j.error_details}


@router.post("/jobs/{job_id}/cancel")
def cancel_ml_job(job_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    j = db.get(MLComputationJob, job_id)
    if j is None:
        raise HTTPException(status_code=404, detail="ML job not found.")
    if j.job_status == "RUNNING":
        j.job_status = "CANCELLED"
        db.commit()
    return {"id": j.id, "status": j.job_status}


@router.get("/experiments")
def list_ml_experiments(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(MLExperiment).order_by(MLExperiment.id.desc()).limit(50)).scalars().all())
    return {"count": len(rows), "items": [{"id": r.id, "experiment_uid": r.experiment_uid, "status": r.status} for r in rows]}


@router.get("/models")
def list_ml_models(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(ModelVersion).order_by(ModelVersion.id.desc()).limit(50)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "model_uid": r.model_uid,
                "model_family": r.model_family,
                "model_version": r.model_version,
                "horizon_name": r.horizon_name,
                "calibration_status": r.calibration_status,
                "evaluation_status": r.evaluation_status,
                "approval_status": r.approval_status,
                "production_approved": False,
                "holdout_status": (r.hyperparameters_json or {}).get("holdout_status", "INDEPENDENT_HOLDOUT_PENDING"),
            }
            for r in rows
        ],
    }


@router.get("/models/{model_id}")
def get_ml_model(model_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    m = db.get(ModelVersion, model_id)
    if m is None:
        raise HTTPException(status_code=404, detail="Model not found.")
    return {"id": m.id, "model_uid": m.model_uid, "model_family": m.model_family, "approval_status": m.approval_status}


@router.get("/models/{model_id}/evaluation")
def get_ml_model_evaluation(model_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    evals = list(db.execute(select(MLModelEvaluation).where(MLModelEvaluation.model_id == model_id)).scalars().all())
    return {"model_id": model_id, "count": len(evals), "items": [{"split_name": e.split_name, "macro_f1": e.macro_f1, "log_loss": e.log_loss} for e in evals]}


@router.get("/predictions/latest")
def get_latest_ml_prediction(horizon_minutes: int = 15, db: Session = Depends(get_db)) -> dict[str, Any]:
    dec_ts, av_ts, f_vec = build_latest_point_in_time_feature_vector(db, horizon_minutes=horizon_minutes)
    return predict_research_probabilities(
        db=db,
        horizon_minutes=horizon_minutes,
        decision_timestamp=dec_ts,
        available_at=av_ts,
        feature_vector=f_vec,
    )


@router.get("/predictions/history")
def get_ml_prediction_history(limit: int = Query(default=50, ge=1, le=500), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(ModelPrediction).order_by(ModelPrediction.decision_timestamp.desc()).limit(limit)).scalars().all())
    return {"count": len(rows), "items": []}


@router.post("/inference/replay", status_code=202)
def trigger_ml_inference_replay(horizon_minutes: int = 15, db: Session = Depends(get_db)) -> dict[str, Any]:
    dec_ts, av_ts, f_vec = build_latest_point_in_time_feature_vector(db, horizon_minutes=horizon_minutes)
    res = predict_research_probabilities(
        db=db,
        horizon_minutes=horizon_minutes,
        decision_timestamp=dec_ts,
        available_at=av_ts,
        feature_vector=f_vec,
    )
    is_blocked = res["model_status"] in ("NOT_TRAINED", "UNAVAILABLE", "REJECTED")
    return {"status": res["model_status"] if is_blocked else "ACCEPTED", **res}


@router.get("/monitoring")
def get_ml_monitoring(db: Session = Depends(get_db)) -> dict[str, Any]:
    return get_latest_monitoring_status(db)


class FrozenResearchDecisionRequest(BaseModel):
    decision_timestamp: datetime | None = None
    available_at: datetime | None = None
    inference_time: datetime | None = None
    horizon_minutes: int = 15
    strategy_direction: str = "NO_TRADE"
    feature_vector: dict[str, Any] | None = None


class FrozenReplayRequest(BaseModel):
    as_of_timestamp: datetime
    horizon_minutes: int = 15


@router.get("/research-decision/latest")
def get_latest_frozen_research_decision(
    horizon_minutes: int = Query(default=15),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return run_authoritative_frozen_decision(
        db,
        mode="LATEST",
        horizon_minutes=horizon_minutes,
        persist_audit=True,
    )


@router.post("/research-decision/replay")
def replay_frozen_research_decision(
    req: FrozenReplayRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return run_authoritative_frozen_decision(
        db,
        mode="HISTORICAL_REPLAY",
        as_of_timestamp=req.as_of_timestamp,
        horizon_minutes=req.horizon_minutes,
        persist_audit=True,
    )


@router.post("/research-decision/evaluate")
def evaluate_frozen_research_decision_endpoint(req: FrozenResearchDecisionRequest) -> dict[str, Any]:
    return evaluate_frozen_research_decision(
        decision_timestamp=req.decision_timestamp,
        available_at=req.available_at,
        inference_time=req.inference_time,
        horizon_minutes=req.horizon_minutes,
        feature_vector=req.feature_vector,
        strategy_direction=req.strategy_direction,
        authoritative=False,
        mode="DIAGNOSTIC",
    )


@router.get("/research-decision/logs")
def list_frozen_research_decision_logs(
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = list(
        db.execute(select(MLResearchDecisionLog).order_by(MLResearchDecisionLog.id.desc()).limit(limit))
        .scalars()
        .all()
    )
    return {
        "count": len(rows),
        "items": [
            {
                "id": int(r.id),
                "mode": r.mode,
                "as_of_timestamp": r.as_of_timestamp.isoformat(),
                "inference_timestamp": r.inference_timestamp.isoformat(),
                "decision_timestamp": r.decision_timestamp.isoformat() if r.decision_timestamp else None,
                "model_uid": r.model_uid,
                "policy_version": r.policy_version,
                "horizon_minutes": r.horizon_minutes,
                "raw_movement_score": r.raw_movement_score,
                "calibrated_movement_probability": r.calibrated_movement_probability,
                "threshold_value": r.threshold_value,
                "strategy_direction": r.strategy_direction,
                "strategy_name": r.strategy_name,
                "decision": r.decision,
                "rejection_reasons": r.rejection_reasons_json,
                "execution_authorized": r.execution_authorized,
            }
            for r in rows
        ],
    }


@router.get("/holdout-readiness")
def get_ml_holdout_readiness(db: Session = Depends(get_db)) -> dict[str, Any]:
    policy = load_frozen_research_policy()
    return {
        **check_independent_holdout_readiness(db, policy),
        "research_only": True,
        "execution_authorized": False,
        "live_trading_enabled": False,
    }
