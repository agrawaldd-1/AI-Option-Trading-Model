from collections import Counter
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.risk import RiskReplayJob, RiskTradeEvaluation, RiskTradeProposal


def compute_risk_statistics(db: Session) -> dict[str, Any]:
    total = int(db.execute(select(func.count(RiskTradeEvaluation.id))).scalar_one())
    approved = int(
        db.execute(select(func.count(RiskTradeEvaluation.id)).where(RiskTradeEvaluation.risk_decision == "RISK_APPROVED")).scalar_one()
    )
    rejected = total - approved
    proposals = int(db.execute(select(func.count(RiskTradeProposal.id))).scalar_one())

    reason_counts: Counter[str] = Counter()
    mode_counts: Counter[str] = Counter()
    rows = db.execute(select(RiskTradeEvaluation.mode, RiskTradeEvaluation.rejection_reasons_json)).all()
    for m, rs in rows:
        mode_counts[str(m)] += 1
        for r in rs or []:
            reason_counts[str(r)] += 1

    latest_job = db.execute(select(RiskReplayJob).order_by(RiskReplayJob.id.desc()).limit(1)).scalar_one_or_none()
    return {
        "total_evaluations": total,
        "approved_count": approved,
        "rejected_count": rejected,
        "proposals_count": proposals,
        "evaluations_by_mode": dict(mode_counts),
        "top_rejection_reasons": dict(reason_counts.most_common(15)),
        "latest_replay_job": latest_job.summary_json if latest_job else None,
        "research_only": True,
        "execution_authorized": False,
    }
