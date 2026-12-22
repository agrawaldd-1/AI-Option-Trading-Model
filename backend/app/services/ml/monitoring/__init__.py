from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ml import MLDriftReport, MLResearchDecisionLog, ModelVersion
from app.services.ml.frozen_policy import load_frozen_research_policy


def compute_score_and_feature_drift(
    baseline_scores: list[float],
    recent_scores: list[float],
    *,
    psi_warn: float = 0.10,
    psi_alert: float = 0.25,
) -> dict[str, Any]:
    """Compute Population Stability Index (PSI) and mean shift for paper-trading score monitoring."""
    if len(baseline_scores) < 10 or len(recent_scores) < 10:
        return {"status": "INSUFFICIENT_SAMPLES", "psi": None, "mean_shift": None}
    base = np.asarray(baseline_scores, dtype=float)
    rec = np.asarray(recent_scores, dtype=float)
    edges = np.quantile(base, np.linspace(0.0, 1.0, 11))
    edges[0] = -np.inf
    edges[-1] = np.inf
    edges = np.unique(edges)
    if len(edges) < 3:
        return {"status": "DEGENERATE_BASELINE", "psi": 0.0, "mean_shift": float(rec.mean() - base.mean())}
    b_cnt, _ = np.histogram(base, bins=edges)
    r_cnt, _ = np.histogram(rec, bins=edges)
    b_pct = np.clip(b_cnt / max(len(base), 1), 1e-6, 1.0)
    r_pct = np.clip(r_cnt / max(len(rec), 1), 1e-6, 1.0)
    psi = float(np.sum((r_pct - b_pct) * np.log(r_pct / b_pct)))
    status = "ALERT" if psi >= psi_alert else ("WARN" if psi >= psi_warn else "OK")
    return {
        "status": status,
        "psi": round(psi, 6),
        "mean_shift": round(float(rec.mean() - base.mean()), 6),
        "baseline_n": int(len(base)),
        "recent_n": int(len(rec)),
    }


def get_latest_monitoring_status(db: Session) -> dict[str, Any]:
    policy = load_frozen_research_policy()
    cand = policy["primary_candidate"]
    primary = db.execute(
        select(ModelVersion).where(ModelVersion.model_uid == cand["model_uid"]).limit(1)
    ).scalar_one_or_none()
    audit_count = int(db.execute(select(func.count(MLResearchDecisionLog.id))).scalar_one())
    latest = db.execute(select(MLDriftReport).order_by(MLDriftReport.id.desc()).limit(1)).scalar_one_or_none()

    readiness = {
        "policy_version": policy["policy_version"],
        "pinned_model_uid": cand["model_uid"],
        "pinned_model_registered": primary is not None,
        "logging_operational": True,
        "logged_research_decisions_count": audit_count,
        "rollback_target": "STRATEGY_ONLY_NO_ML_FILTER",
        "rollback_operational": False,
        "research_only": True,
        "execution_authorized": False,
        "holdout_status": policy["holdout_status"],
    }
    if latest is None:
        return {
            "status": "NOT_AVAILABLE",
            "message": "Frozen primary research candidate pinned; durable audit logging is operational while automated drift & rollback execution remain unconfigured.",
            "paper_trading_readiness": readiness,
            "report": {},
        }
    return {
        "status": latest.status,
        "created_at": latest.created_at.isoformat(),
        "paper_trading_readiness": readiness,
        "report": latest.report_json,
    }
