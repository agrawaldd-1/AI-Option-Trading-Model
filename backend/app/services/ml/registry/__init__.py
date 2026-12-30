import hashlib
import json
import stat
import sys
import threading
import zipfile
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ml import MLModelEvaluation, ModelVersion
from app.services.ml.wrappers import MulticlassToBinaryMoveWrapper

EXPECTED_CANDIDATE_DIRS = (
    "full_99_baseline_control",
    "compact_48_sector_enriched",
    "challenger_148_all_enriched",
)
PRIMARY_CANDIDATE_UID_PREFIX = "full_99_baseline_control_binary_lr_"
_LOAD_LOCK = threading.Lock()
_ARTIFACT_CACHE: dict[str, tuple[int, int, Any]] = {}


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_portable_artifact(path: Path) -> Any:
    """
    Load an actual joblib artifact (including CalibratedClassifierCV wrapping
    MulticlassToBinaryMoveWrapper) once per process without a plain pickle fallback
    or file mutation.
    """
    import joblib  # type: ignore[import-not-found]

    resolved = str(path.resolve())
    st = path.stat()
    sig = (st.st_mtime_ns, st.st_size)

    with _LOAD_LOCK:
        cached = _ARTIFACT_CACHE.get(resolved)
        if cached is not None and cached[0] == sig[0] and cached[1] == sig[1]:
            return cached[2]

        main_mod = sys.modules.get("__main__")
        had_attr = main_mod is not None and hasattr(main_mod, "MulticlassToBinaryMoveWrapper")
        prev_attr = getattr(main_mod, "MulticlassToBinaryMoveWrapper", None) if had_attr else None
        if main_mod is not None and not had_attr:
            setattr(main_mod, "MulticlassToBinaryMoveWrapper", MulticlassToBinaryMoveWrapper)
        try:
            obj = joblib.load(path)
            _ARTIFACT_CACHE[resolved] = (sig[0], sig[1], obj)
            return obj
        finally:
            if main_mod is not None and not had_attr:
                delattr(main_mod, "MulticlassToBinaryMoveWrapper")
            elif main_mod is not None and had_attr:
                setattr(main_mod, "MulticlassToBinaryMoveWrapper", prev_attr)


def verify_model_artifact(model: ModelVersion) -> tuple[bool, str | None]:
    """Verify artifact path, existence, and SHA-256 checksum before any model load."""
    if model.approval_status not in ("RESEARCH_CANDIDATE", "APPROVED_FOR_RESEARCH", "VALIDATED"):
        return False, f"MODEL_NOT_APPROVED:{model.approval_status}"
    if not model.artifact_path or not model.artifact_checksum:
        return False, "MISSING_ARTIFACT_PROVENANCE"
    p = Path(model.artifact_path)
    if not p.exists() or not p.is_file() or p.is_symlink():
        return False, "ARTIFACT_FILE_NOT_FOUND"
    actual = compute_file_sha256(p)
    if actual != model.artifact_checksum:
        return False, "ARTIFACT_CHECKSUM_MISMATCH"
    return True, None


def get_approved_research_model(
    db: Session,
    *,
    horizon_name: str,
    preferred_uid_prefix: str = PRIMARY_CANDIDATE_UID_PREFIX,
) -> ModelVersion | None:
    """
    Explicitly select the primary research candidate (full_99_baseline_control binary_lr)
    rather than whichever model has the latest database ID.
    """
    return db.execute(
        select(ModelVersion)
        .where(
            ModelVersion.horizon_name == horizon_name,
            ModelVersion.approval_status.in_(("APPROVED_FOR_RESEARCH", "RESEARCH_CANDIDATE")),
            ModelVersion.model_uid.startswith(preferred_uid_prefix),
        )
        .order_by(ModelVersion.id.asc())
        .limit(1)
    ).scalar_one_or_none()


def _verify_bundle_checksums(dest_dir: Path) -> None:
    chk_file = dest_dir / "checksums.sha256"
    if not chk_file.exists():
        raise ValueError("Missing checksums.sha256 in artifact bundle.")
    entries = [ln.strip() for ln in chk_file.read_text().splitlines() if ln.strip()]
    if not entries:
        raise ValueError("Empty checksums.sha256 in artifact bundle.")
    for line in entries:
        exp_h, rel_path = line.split(maxsplit=1)
        rel_clean = rel_path.strip()
        if ".." in Path(rel_clean).parts or Path(rel_clean).is_absolute():
            raise ValueError(f"Unsafe path in checksums.sha256: {rel_clean}")
        f_path = dest_dir / rel_clean
        if not f_path.exists() or not f_path.is_file() or f_path.is_symlink():
            raise FileNotFoundError(f"Missing or invalid artifact file listed in checksums: {rel_clean}")
        if compute_file_sha256(f_path) != exp_h:
            raise ValueError(f"Internal artifact checksum mismatch: {rel_clean}")


def import_research_artifact_bundle(
    *,
    db: Session,
    zip_path: Path,
    expected_zip_sha256: str,
    artifacts_root_dir: Path,
) -> list[ModelVersion]:
    """
    Validate and import a Colab research artifact ZIP into immutable storage,
    verify internal checksums & provenance, and register all 6 RESEARCH_CANDIDATE models.
    Fails closed on any missing required file, symlink, path traversal, or checksum mismatch.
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
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise ValueError(f"Refusing symlink in artifact ZIP: {info.filename}")
                norm = info.filename.replace("\\", "/")
                if norm.startswith("/") or ".." in norm.split("/"):
                    raise ValueError(f"Unsafe path in artifact ZIP: {info.filename}")
                if norm.endswith("/"):
                    continue
                target = dest_dir / norm
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, target.open("wb") as dst:
                    dst.write(src.read())

    _verify_bundle_checksums(dest_dir)

    registered: list[ModelVersion] = []
    for cand_name in EXPECTED_CANDIDATE_DIRS:
        cand_dir = dest_dir / cand_name
        if not cand_dir.is_dir():
            raise FileNotFoundError(f"Missing required candidate directory: {cand_name}")

        prov_path = cand_dir / "provenance.json"
        metrics_path = cand_dir / "metrics.json"
        schema_path = cand_dir / "feature_schema.json"
        for req_meta in (prov_path, metrics_path, schema_path):
            if not req_meta.exists():
                raise FileNotFoundError(f"Missing required metadata file: {req_meta}")

        prov = json.loads(prov_path.read_text())
        if prov.get("status") != "RESEARCH_ONLY":
            raise ValueError(f"Refusing non-RESEARCH_ONLY artifact: {cand_name}")
        if prov.get("live_trading_enabled") or prov.get("execution_authorized"):
            raise ValueError(f"Refusing execution-authorized artifact: {cand_name}")

        metrics = json.loads(metrics_path.read_text())
        schema = json.loads(schema_path.read_text())
        for form_key, art_name in (
            ("binary_lr", "binary_movement_calibrator_sigmoid.joblib"),
            ("multiclass_sum", "multiclass_movement_calibrator_sigmoid.joblib"),
        ):
            art_path = cand_dir / art_name
            if not art_path.exists():
                raise FileNotFoundError(f"Missing required calibrated artifact: {art_path}")
            art_sha = compute_file_sha256(art_path)
            model_uid = f"{cand_name}_{form_key}_{art_sha[:8]}"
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
