from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.risk import require_risk_auth
from app.core.config import get_settings
from app.db.session import get_db
from app.models.live_data import LiveIngestionJob
from app.services.scheduler import (
    SchedulerAction,
    _EXEC_LOCK,
    is_nse_trading_day,
    next_nse_trading_day,
    run_scheduled_action,
    verify_frozen_artifact_checksums,
    verify_scheduler_request,
)

router = APIRouter(prefix="/scheduler", tags=["Market Session Scheduler"])


class SchedulerTriggerRequest(BaseModel):
    action: SchedulerAction
    dry_run: bool = False


@router.get("/status", dependencies=[Depends(require_risk_auth)])
def scheduler_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    from datetime import datetime
    from app.services.scheduler import IST

    s = get_settings()
    today_ist = datetime.now(IST).date()
    trading_ok, reason = is_nse_trading_day(today_ist)
    running = db.execute(select(func.count(LiveIngestionJob.id)).where(LiveIngestionJob.status == "RUNNING")).scalar() or 0
    return {
        "timezone": "Asia/Kolkata",
        "today_ist": today_ist.isoformat(),
        "is_trading_day": trading_ok,
        "non_trading_reason": reason,
        "next_trading_day": next_nse_trading_day(today_ist).isoformat(),
        "running_workers": running,
        "frozen_checksums": verify_frozen_artifact_checksums()["all_matched"],
        "live_trading_enabled": s.LIVE_TRADING_ENABLED,
        "fyers_data_enabled": s.FYERS_DATA_ENABLED,
    }


@router.post("/trigger")
def trigger_scheduler_action(
    body: SchedulerTriggerRequest,
    x_scheduler_secret: str | None = Header(default=None),
    x_scheduler_timestamp: str | None = Header(default=None),
    x_idempotency_key: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    s = get_settings()
    with _EXEC_LOCK:
        ok, err, cached, eff_key = verify_scheduler_request(
            secret_header=x_scheduler_secret,
            timestamp_header=x_scheduler_timestamp,
            idempotency_key=x_idempotency_key,
            action=body.action,
            dry_run=body.dry_run,
            db=db,
            settings=s,
        )
        if not ok:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=err)
        if err == "DUPLICATE_IDEMPOTENCY_KEY" and cached is not None:
            return {"idempotent_replay": True, **cached}
        return run_scheduled_action(
            db,
            action=body.action,
            idempotency_key=eff_key,
            dry_run=body.dry_run,
            settings=s,
        )
