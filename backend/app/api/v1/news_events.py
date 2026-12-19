from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.phase9_intelligence import (
    EconomicEvent,
    EconomicEventVersion,
    NewsArticle,
    NewsArticleVersion,
    NewsClassification,
)
from app.services.events.calendar import load_events_config
from app.services.events.event_risk import evaluate_event_risk, mask_future_event_fields
from app.services.events.schemas import CanonicalEconomicEvent
from app.services.news.aggregation import aggregate_news_sentiment
from app.services.news.configuration import load_news_config
from app.services.news.providers.disabled_provider import DisabledExternalNewsProvider
from app.services.news.schemas import CanonicalNewsArticle

news_router = APIRouter(prefix="/news", tags=["News Intelligence"])
events_router = APIRouter(prefix="/events", tags=["Economic Events"])


def _load_db_articles(db: Session, as_of: datetime | None, limit: int = 100) -> list[CanonicalNewsArticle]:
    stmt = (
        select(NewsArticle, NewsClassification)
        .outerjoin(NewsClassification, NewsClassification.article_db_id == NewsArticle.id)
        .order_by(NewsArticle.available_at.desc())
    )
    if as_of is not None:
        stmt = stmt.where(NewsArticle.available_at <= as_of)
    rows = db.execute(stmt.limit(limit)).all()
    ver_by_art: dict[int, NewsArticleVersion] = {}
    if as_of is not None and rows:
        art_ids = [r[0].id for r in rows]
        v_rows = list(
            db.execute(
                select(NewsArticleVersion)
                .where(NewsArticleVersion.article_db_id.in_(art_ids), NewsArticleVersion.available_at <= as_of)
                .order_by(NewsArticleVersion.available_at.asc(), NewsArticleVersion.version_seq.asc())
            )
            .scalars()
            .all()
        )
        for v in v_rows:
            ver_by_art[v.article_db_id] = v

    out: list[CanonicalNewsArticle] = []
    for art, cls in rows:
        ver = ver_by_art.get(art.id)
        out.append(
            CanonicalNewsArticle(
                article_id=art.article_id,
                headline=ver.headline if ver else art.headline,
                summary=ver.summary if ver else art.summary,
                source_name=art.source_name,
                source_url=art.source_url,
                published_at=art.published_at,
                first_observed_at=art.first_observed_at,
                available_at=art.available_at,
                language=art.language,
                is_near_duplicate=art.is_near_duplicate,
                cluster_id=art.cluster_id,
                relevance_status=cls.relevance_status if cls else "UNKNOWN",
                topics=cls.topics_json if cls else [],
                sentiment=cls.sentiment if cls else "UNKNOWN",
                sentiment_score=cls.sentiment_score if cls else None,
                impact_level=cls.impact_level if cls else "UNKNOWN",
                event_category=cls.event_category if cls else "OTHER",
            )
        )
    return out


@news_router.get("/articles")
def get_news_articles(
    as_of_timestamp: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    items = _load_db_articles(db, as_of_timestamp, limit)
    return {
        "status": "AVAILABLE_WITH_ARTICLES" if items else "HISTORICAL_NEWS_UNAVAILABLE",
        "count": len(items),
        "items": [i.model_dump(mode="json") for i in items],
    }


@news_router.get("/sentiment")
def get_news_sentiment(
    as_of_timestamp: datetime | None = None,
    window_minutes: int = Query(default=60, ge=5, le=10080),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cfg = load_news_config()
    as_of = as_of_timestamp or datetime.now(timezone.utc)
    articles = _load_db_articles(db, as_of, limit=500)
    agg = aggregate_news_sentiment(articles, as_of, window_minutes, cfg, provider_available=bool(articles))
    return agg.model_dump(mode="json")


@news_router.get("/coverage")
def get_news_coverage(db: Session = Depends(get_db)) -> dict[str, Any]:
    cnt = db.execute(select(func.count(NewsArticle.id))).scalar_one()
    min_max = db.execute(select(func.min(NewsArticle.published_at), func.max(NewsArticle.published_at))).one()
    return {
        "status": "AVAILABLE_WITH_ARTICLES" if cnt > 0 else "HISTORICAL_NEWS_UNAVAILABLE",
        "total_articles": int(cnt),
        "earliest_published_at": min_max[0].isoformat() if min_max[0] else None,
        "latest_published_at": min_max[1].isoformat() if min_max[1] else None,
    }


@news_router.get("/providers/status")
def get_news_providers_status() -> dict[str, Any]:
    ext = DisabledExternalNewsProvider().get_provider_status()
    return {
        "providers": [
            ext,
            {"provider_name": "offline_json_csv_importer", "enabled": True, "status": "READY_FOR_VERIFIED_IMPORT"},
        ]
    }


def _load_db_events(db: Session, as_of: datetime | None) -> list[CanonicalEconomicEvent]:
    rows = list(db.execute(select(EconomicEvent).order_by(EconomicEvent.scheduled_at.asc())).scalars().all())
    ver_by_ev: dict[int, EconomicEventVersion] = {}
    if as_of is not None and rows:
        ev_ids = [r.id for r in rows]
        v_rows = list(
            db.execute(
                select(EconomicEventVersion)
                .where(EconomicEventVersion.event_db_id.in_(ev_ids), EconomicEventVersion.available_at <= as_of)
                .order_by(EconomicEventVersion.available_at.asc(), EconomicEventVersion.version_seq.asc())
            )
            .scalars()
            .all()
        )
        for v in v_rows:
            ver_by_ev[v.event_db_id] = v

    out: list[CanonicalEconomicEvent] = []
    for r in rows:
        ver = ver_by_ev.get(r.id)
        ev = CanonicalEconomicEvent(
            event_id=r.event_id,
            event_name=r.event_name,
            category=r.category,
            scheduled_at=ver.scheduled_at if ver else r.scheduled_at,
            schedule_known_at=r.schedule_known_at,
            actual_release_at=r.actual_release_at,
            available_at=ver.available_at if ver else r.available_at,
            expected_value=r.expected_value,
            actual_value=ver.actual_value if ver else r.actual_value,
            previous_value=r.previous_value,
            source=r.source,
            impact_level=r.impact_level,  # type: ignore[arg-type]
            status=(ver.status if ver else r.status),  # type: ignore[arg-type]
        )
        if as_of is not None:
            masked = mask_future_event_fields(ev, as_of)
            if masked is not None:
                out.append(masked)
        else:
            out.append(ev)
    return out


@events_router.get("/calendar")
def get_events_calendar(
    as_of_timestamp: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    items = _load_db_events(db, as_of_timestamp)
    return {
        "coverage_status": "VERIFIED" if items else "ECONOMIC_EVENT_COVERAGE_UNKNOWN",
        "count": len(items),
        "items": [i.model_dump(mode="json") for i in items],
    }


@events_router.get("/upcoming")
def get_upcoming_events(
    as_of_timestamp: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    as_of = as_of_timestamp or datetime.now(timezone.utc)
    items = [e for e in _load_db_events(db, as_of) if e.scheduled_at is not None and e.scheduled_at >= as_of and e.status not in ("CANCELLED", "COMPLETED")]
    return {
        "as_of": as_of.isoformat(),
        "coverage_status": "VERIFIED" if items else "ECONOMIC_EVENT_COVERAGE_UNKNOWN",
        "count": len(items),
        "items": [i.model_dump(mode="json") for i in items],
    }


@events_router.get("/risk")
def get_events_risk(
    as_of_timestamp: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cfg = load_events_config()
    as_of = as_of_timestamp or datetime.now(timezone.utc)
    events = _load_db_events(db, as_of)
    res = evaluate_event_risk(events, as_of, cfg, calendar_verified=bool(events))
    return res.model_dump(mode="json")
