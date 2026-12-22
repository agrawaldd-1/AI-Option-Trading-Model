from typing import Any
from sqlalchemy.orm import Session

from app.services.ml.frozen_policy import check_independent_holdout_readiness, load_frozen_research_policy


def get_holdout_collection_status(db: Session) -> dict[str, Any]:
    """
    Audit post-2026-11-09 independent holdout collection readiness without inspecting
    any holdout outcomes or tuning the frozen model.
    """
    policy = load_frozen_research_policy()
    readiness = check_independent_holdout_readiness(db, policy)
    return {
        **readiness,
        "research_only": True,
        "execution_authorized": False,
        "outcomes_exposed": False,
    }
