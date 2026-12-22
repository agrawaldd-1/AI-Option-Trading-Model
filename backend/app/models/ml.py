from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MLFeatureDefinition(Base):
    __tablename__ = "ml_feature_definitions"
    __table_args__ = (UniqueConstraint("feature_name", "schema_version", name="uq_ml_feat_name_ver"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    feature_name: Mapped[str] = mapped_column(String(128), nullable=False)
    dtype: Mapped[str] = mapped_column(String(24), nullable=False)
    source_module: Mapped[str] = mapped_column(String(64), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    calculation_rule: Mapped[str] = mapped_column(Text, nullable=False)
    availability_rule: Mapped[str] = mapped_column(Text, nullable=False)
    warmup_bars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_policy: Mapped[str] = mapped_column(String(32), nullable=False)
    required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False)


class MLDatasetVersion(Base):
    __tablename__ = "ml_dataset_versions"
    __table_args__ = (
        UniqueConstraint("dataset_uid", "research_profile", "horizon_name", name="uq_ml_ds_uid_prof_hor"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_uid: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    dataset_version: Mapped[str] = mapped_column(String(32), nullable=False)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    research_profile: Mapped[str] = mapped_column(String(48), nullable=False)
    horizon_name: Mapped[str] = mapped_column(String(16), nullable=False)
    feature_schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    label_schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    configuration_hash: Mapped[str] = mapped_column(String(32), nullable=False)
    total_source_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    accepted_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    rejected_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    feature_count: Mapped[int] = mapped_column(Integer, nullable=False)
    coverage_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    coverage_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    export_dir: Mapped[str] = mapped_column(Text, nullable=False)
    manifest_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class MLDatasetSplit(Base):
    __tablename__ = "ml_dataset_splits"
    __table_args__ = (UniqueConstraint("dataset_id", "split_name", name="uq_ml_split_ds_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_id: Mapped[int] = mapped_column(Integer, ForeignKey("ml_dataset_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    split_name: Mapped[str] = mapped_column(String(24), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    start_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    class_distribution_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    parquet_path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)


class MLDatasetQualityReport(Base):
    __tablename__ = "ml_dataset_quality_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_id: Mapped[int] = mapped_column(Integer, ForeignKey("ml_dataset_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    quality_status: Mapped[str] = mapped_column(String(24), nullable=False)
    leakage_status: Mapped[str] = mapped_column(String(24), nullable=False)
    report_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    leakage_report_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class MLExperiment(Base):
    __tablename__ = "ml_experiments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    experiment_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    dataset_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("ml_dataset_versions.id", ondelete="SET NULL"), nullable=True)
    research_profile: Mapped[str] = mapped_column(String(48), nullable=False)
    horizon_name: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PLANNED")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class ModelVersion(Base):
    __tablename__ = "model_versions"
    __table_args__ = (UniqueConstraint("model_uid", "model_version", name="uq_ml_model_uid_ver"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_uid: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    model_family: Mapped[str] = mapped_column(String(48), nullable=False)
    model_version: Mapped[str] = mapped_column(String(32), nullable=False)
    experiment_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("ml_experiments.id", ondelete="SET NULL"), nullable=True)
    dataset_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    dataset_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    feature_schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    label_schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    horizon_name: Mapped[str] = mapped_column(String(16), nullable=False)
    hyperparameters_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    library_versions_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    artifact_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    artifact_checksum: Mapped[str | None] = mapped_column(String(64), nullable=True)
    calibration_status: Mapped[str] = mapped_column(String(24), nullable=False, default="NOT_AVAILABLE")
    evaluation_status: Mapped[str] = mapped_column(String(24), nullable=False, default="NOT_EVALUATED")
    approval_status: Mapped[str] = mapped_column(String(32), nullable=False, default="REGISTERED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class MLModelEvaluation(Base):
    __tablename__ = "ml_model_evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[int] = mapped_column(Integer, ForeignKey("model_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    split_name: Mapped[str] = mapped_column(String(24), nullable=False)
    accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    balanced_accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    macro_f1: Mapped[float | None] = mapped_column(Float, nullable=True)
    weighted_f1: Mapped[float | None] = mapped_column(Float, nullable=True)
    log_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    brier_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    ece: Mapped[float | None] = mapped_column(Float, nullable=True)
    metrics_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class MLWalkForwardResult(Base):
    __tablename__ = "ml_walk_forward_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[int] = mapped_column(Integer, ForeignKey("model_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    fold_index: Mapped[int] = mapped_column(Integer, nullable=False)
    train_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    train_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    val_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    val_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    metrics_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class ModelPrediction(Base):
    __tablename__ = "model_predictions"
    __table_args__ = (
        Index("ix_ml_pred_ts_model", "underlying", "decision_timestamp", "model_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    model_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("model_versions.id", ondelete="SET NULL"), nullable=True)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    decision_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    forecast_horizon_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    probability_up: Mapped[float | None] = mapped_column(Float, nullable=True)
    probability_down: Mapped[float | None] = mapped_column(Float, nullable=True)
    probability_sideways: Mapped[float | None] = mapped_column(Float, nullable=True)
    calibration_status: Mapped[str] = mapped_column(String(24), nullable=False, default="NOT_AVAILABLE")
    model_status: Mapped[str] = mapped_column(String(24), nullable=False, default="NOT_TRAINED")
    inference_latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    rejection_reasons_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    execution_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class MLDriftReport(Base):
    __tablename__ = "ml_drift_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("model_versions.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="NOT_AVAILABLE")
    report_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class MLComputationJob(Base):
    __tablename__ = "ml_computation_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    job_type: Mapped[str] = mapped_column(String(32), nullable=False)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    research_profile: Mapped[str] = mapped_column(String(48), nullable=False)
    horizon_name: Mapped[str] = mapped_column(String(16), nullable=False)
    job_status: Mapped[str] = mapped_column(String(24), nullable=False, default="RUNNING")
    processed_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    accepted_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_memory_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MLResearchDecisionLog(Base):
    __tablename__ = "ml_research_decision_logs"
    __table_args__ = (
        UniqueConstraint(
            "mode",
            "model_uid",
            "policy_version",
            "as_of_timestamp",
            name="uq_ml_res_dec_audit",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    mode: Mapped[str] = mapped_column(String(24), nullable=False)
    as_of_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    inference_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decision_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    available_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    model_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    horizon_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_movement_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    calibrated_movement_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    threshold_value: Mapped[float] = mapped_column(Float, nullable=False)
    strategy_direction: Mapped[str] = mapped_column(String(24), nullable=False)
    strategy_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    rejection_reasons_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    feature_provenance_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    execution_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
