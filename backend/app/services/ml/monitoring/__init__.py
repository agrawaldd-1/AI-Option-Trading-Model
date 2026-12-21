from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ml import MLDriftReport


def get_latest_monitoring_status(db: Session) -> dict[str, Any]:
    latest = db.execute(select(MLDriftReport).order_by(MLDriftReport.id.desc()).limit(1)).scalar_one_or_none()
    if latest is None:
        return {
            "status": "NOT_AVAILABLE",
            "message": "No trained ML model is deployed yet; drift monitoring activates after Phase 11B training.",
            "report": {},
        }
    return {
        "status": latest.status,
        "created_at": latest.created_at.isoformat(),
        "report": latest.report_json,
    }
