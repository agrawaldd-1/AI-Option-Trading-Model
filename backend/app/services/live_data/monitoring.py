from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.live_data import LiveFeedHealth, LiveIngestionJob
from app.services.live_data.session_scheduler import get_market_session_state


def get_live_feed_health_status(db: Session) -> dict[str, Any]:
    latest = db.execute(select(LiveFeedHealth).order_by(LiveFeedHealth.id.desc()).limit(1)).scalar_one_or_none()
    session_state = get_market_session_state()
    if latest is None:
        return {
            "provider": "fyers",
            "feed_status": "DISCONNECTED",
            "ws_connected": False,
            "last_event_at": None,
            "delay_seconds": None,
            "reconnect_count": 0,
            "market_session": session_state,
        }
    return {
        "provider": latest.provider,
        "feed_status": latest.feed_status,
        "ws_connected": latest.ws_connected,
        "last_event_at": latest.last_event_at.isoformat() if latest.last_event_at else None,
        "delay_seconds": latest.delay_seconds,
        "reconnect_count": latest.reconnect_count,
        "error_message": latest.error_message,
        "market_session": session_state,
    }


def list_live_ingestion_jobs(db: Session, limit: int = 20) -> list[dict[str, Any]]:
    rows = list(db.execute(select(LiveIngestionJob).order_by(LiveIngestionJob.id.desc()).limit(limit)).scalars().all())
    return [
        {
            "job_uid": r.job_uid,
            "job_type": r.job_type,
            "status": r.status,
            "symbols_count": r.symbols_count,
            "events_received": r.events_received,
            "candles_persisted": r.candles_persisted,
            "quotes_persisted": r.quotes_persisted,
            "gaps_detected": r.gaps_detected,
            "started_at": r.started_at.isoformat(),
            "completed_at": r.completed_at.isoformat() if r.completed_at else None,
        }
        for r in rows
    ]
