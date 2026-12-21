import hashlib
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ml import ModelVersion


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_model_artifact(model: ModelVersion) -> tuple[bool, str | None]:
    """Verify artifact path, existence, and SHA-256 checksum before any model load."""
    if model.approval_status not in ("VALIDATED", "APPROVED_FOR_RESEARCH"):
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
            ModelVersion.approval_status == "APPROVED_FOR_RESEARCH",
        )
        .order_by(ModelVersion.id.desc())
        .limit(1)
    ).scalar_one_or_none()
