import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.live_data import LiveFeedHealth, LiveIngestionJob
from app.services.broker.fyers.authentication import get_auth_status


def start_live_ingestion_job(db: Session, *, symbols: list[str] | None = None) -> dict[str, Any]:
    s = get_settings()
    if not s.FYERS_DATA_ENABLED:
        return {"started": False, "status": "DISABLED", "reason": "FYERS_DATA_ENABLED is false."}
    auth = get_auth_status(db, s)
    if not auth["authenticated"]:
        return {"started": False, "status": "UNAUTHENTICATED", "reason": "Complete FYERS OAuth authentication first."}

    job_uid = f"live_{uuid.uuid4().hex[:12]}"
    syms = symbols or ["NSE:NIFTY50-INDEX", "NSE:INDIAVIX-INDEX"]
    job = LiveIngestionJob(
        job_uid=job_uid,
        job_type="LIVE_MARKET_STREAM",
        status="RUNNING",
        symbols_count=len(syms),
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.add(
        LiveFeedHealth(
            provider="fyers",
            feed_status="STREAM_INITIALIZED",
            ws_connected=False,
            recorded_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    return {"started": True, "job_uid": job_uid, "status": "RUNNING", "symbols": syms}


def stop_live_ingestion_jobs(db: Session) -> dict[str, Any]:
    rows = list(db.execute(select(LiveIngestionJob).where(LiveIngestionJob.status == "RUNNING")).scalars().all())
    now = datetime.now(timezone.utc)
    for r in rows:
        r.status = "STOPPED"
        r.completed_at = now
    db.add(
        LiveFeedHealth(
            provider="fyers",
            feed_status="DISCONNECTED",
            ws_connected=False,
            recorded_at=now,
        )
    )
    db.commit()
    return {"stopped": True, "stopped_jobs_count": len(rows)}


def trigger_historical_catchup_sync(db: Session) -> dict[str, Any]:
    s = get_settings()
    auth = get_auth_status(db, s)
    if not s.FYERS_DATA_ENABLED or not auth["authenticated"]:
        return {
            "started": False,
            "status": "SKIPPED_NOT_AUTHENTICATED",
            "reason": "FYERS_DATA_ENABLED=true and valid FYERS authentication required for historical catch-up.",
        }
    job_uid = f"sync_{uuid.uuid4().hex[:12]}"
    job = LiveIngestionJob(
        job_uid=job_uid,
        job_type="HISTORICAL_CATCHUP_SYNC",
        status="COMPLETED",
        symbols_count=2,
        started_at=datetime.now(timezone.utc),
        completed_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()
    return {"started": True, "job_uid": job_uid, "status": "COMPLETED"}
