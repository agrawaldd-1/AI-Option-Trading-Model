import hashlib
import json
import pickle
import zipfile
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ml import MLModelEvaluation, ModelVersion
from app.services.ml.wrappers import MulticlassToBinaryMoveWrapper


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class _PortableUnpickler(pickle.Unpickler):
    """Maps legacy __main__.MulticlassToBinaryMoveWrapper to importable module."""

    def find_class(self, module: str, name: str):
        if module == "__main__" and name == "MulticlassToBinaryMoveWrapper":
            return MulticlassToBinaryMoveWrapper
        return super().find_class(module, name)


def load_portable_artifact(path: Path) -> Any:
    """Load a joblib or pickle artifact safely without mutating the original file."""
    try:
        import joblib  # type: ignore[import-not-found]

        return joblib.load(path)
    except (ImportError, AttributeError):
        with path.open("rb") as f:
            return _PortableUnpickler(f).load()


def verify_model_artifact(model: ModelVersion) -> tuple[bool, str | None]:
    """Verify artifact path, existence, and SHA-256 checksum before any model load."""
    if model.approval_status not in ("RESEARCH_CANDIDATE", "APPROVED_FOR_RESEARCH", "VALIDATED"):
        return False, f"MODEL_NOT_APPROVED:{model.approval_status}"
    if not model.artifact_path or not model.artifact_checksum:
        return False, "MISSING_ARTIFACT_PROVENANCE"
    p = Path(model.artifact_path)
    if not p.exists() or not p.is_file():
        return False, "ARTIFACT_FILE_NOT_FOUND"
    actual = compute_file_sha256(p)
    if actual != model.artifact_checksum:
        return False, "ARTIFACT_CHECKSUM_MISMATCH"
    return True, None


def get_approved_research_model(
    db: Session,
    *,
    horizon_name: str,
) -> ModelVersion | None:
    return db.execute(
        select(ModelVersion)
        .where(
            ModelVersion.horizon_name == horizon_name,
            ModelVersion.approval_status.in_(("APPROVED_FOR_RESEARCH", "RESEARCH_CANDIDATE")),
        )
        .order_by(ModelVersion.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def import_research_artifact_bundle(
    *,
    db: Session,
    zip_path: Path,
    expected_zip_sha256: str,
    artifacts_root_dir: Path,
) -> list[ModelVersion]:
    """
    Validate and import a Colab research artifact ZIP into immutable storage,
    verify internal checksums & provenance, and register RESEARCH_CANDIDATE models.
    Never overwrites existing artifacts or marks models production-approved.
    """
    if not zip_path.exists() or not zip_path.is_file():
        raise FileNotFoundError(f"Artifact bundle not found: {zip_path}")

    actual_zip_sha = compute_file_sha256(zip_path)
    if actual_zip_sha != expected_zip_sha256:
        raise ValueError(f"ZIP SHA-256 mismatch: expected={expected_zip_sha256}, actual={actual_zip_sha}")

    dest_dir = artifacts_root_dir / f"bundle_{actual_zip_sha[:12]}"
    if not dest_dir.exists():
        dest_dir.mkdir(parents=True, exist_ok=False)
        with zipfile.ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                norm = info.filename.replace("\\", "/")
                if norm.endswith("/") or ".." in norm.split("/"):
                    continue
                target = dest_dir / norm
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, target.open("wb") as dst:
                    dst.write(src.read())

    chk_file = dest_dir / "checksums.sha256"
    if not chk_file.exists():
        raise ValueError("Missing checksums.sha256 in artifact bundle.")
    for line in chk_file.read_text().strip().splitlines():
        if not line.strip():
            continue
        exp_h, rel_path = line.split(maxsplit=1)
        f_path = dest_dir / rel_path.strip()
        if not f_path.exists() or compute_file_sha256(f_path) != exp_h:
            raise ValueError(f"Internal artifact checksum mismatch: {rel_path}")

    registered: list[ModelVersion] = []
    for cand_dir in sorted([p for p in dest_dir.iterdir() if p.is_dir()]):
        prov_path = cand_dir / "provenance.json"
        metrics_path = cand_dir / "metrics.json"
        schema_path = cand_dir / "feature_schema.json"
        if not (prov_path.exists() and metrics_path.exists() and schema_path.exists()):
            continue

        prov = json.loads(prov_path.read_text())
        if prov.get("status") != "RESEARCH_ONLY":
            raise ValueError(f"Refusing non-RESEARCH_ONLY artifact: {cand_dir.name}")
        if prov.get("live_trading_enabled") or prov.get("execution_authorized"):
            raise ValueError(f"Refusing execution-authorized artifact: {cand_dir.name}")

        metrics = json.loads(metrics_path.read_text())
        schema = json.loads(schema_path.read_text())
        for form_key, art_name in (
            ("binary_lr", "binary_calibrator_sigmoid.joblib"),
            ("multiclass_sum", "multiclass_movement_calibrator_sigmoid.joblib"),
        ):
            art_path = cand_dir / art_name
            if not art_path.exists():
                continue
            art_sha = compute_file_sha256(art_path)
            model_uid = f"{cand_dir.name}_{form_key}_{art_sha[:8]}"
            existing = db.execute(
                select(ModelVersion).where(ModelVersion.model_uid == model_uid, ModelVersion.model_version == "11b11")
            ).scalar_one_or_none()
            if existing is not None:
                registered.append(existing)
                continue

            mv = ModelVersion(
                model_uid=model_uid,
                model_family=f"LOGISTIC_REGRESSION_{form_key.upper()}",
                model_version="11b11",
                dataset_uid=prov.get("dataset_uid", "dataset_v1.1.1_15m_spot_directional_737715a001"),
                dataset_hash=prov.get("dataset_content_hash", ""),
                feature_schema_version="1.1.1",
                label_schema_version="1.0.0",
                horizon_name="15m",
                hyperparameters_json={
                    **prov.get("model_params", {}),
                    "n_features": schema.get("n_features"),
                    "feature_schema_path": str(schema_path),
                    "holdout_status": prov.get("holdout_status", "INDEPENDENT_HOLDOUT_PENDING"),
                    "production_approved": False,
                },
                library_versions_json=prov.get("library_versions", {}),
                artifact_path=str(art_path),
                artifact_checksum=art_sha,
                calibration_status="CALIBRATED_ON_CAL_FIT",
                evaluation_status="RESEARCH_EVALUATED",
                approval_status="RESEARCH_CANDIDATE",
            )
            db.add(mv)
            db.flush()

            val_m = metrics.get("validation_uncalibrated", {}).get(form_key, {})
            cal_m = metrics.get("calibration_review_calibrated", {}).get(form_key, {})
            for sp_name, m_dict in (("validation", val_m), ("cal_review", cal_m)):
                if m_dict:
                    db.add(
                        MLModelEvaluation(
                            model_id=mv.id,
                            split_name=sp_name,
                            log_loss=m_dict.get("binary_log_loss"),
                            brier_score=m_dict.get("binary_brier_score"),
                            ece=m_dict.get("movement_ece"),
                            metrics_json=m_dict,
                        )
                    )
            registered.append(mv)

    db.commit()
    return registered
