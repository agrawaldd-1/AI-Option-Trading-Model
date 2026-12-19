import re
from datetime import datetime
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from app.services.news.schemas import CanonicalNewsArticle

UTC = ZoneInfo("UTC")
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _sanitize_untrusted_text(text: str | None) -> str | None:
    """Strip HTML/control characters; treat article text strictly as untrusted data."""
    if text is None:
        return None
    cleaned = _HTML_TAG_RE.sub(" ", str(text))
    cleaned = " ".join(cleaned.split())
    return cleaned[:2000] if cleaned else None


def _parse_tz_aware_dt(val: Any) -> datetime | None:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val.astimezone(UTC) if val.tzinfo is not None else None
    if isinstance(val, str):
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return None
        return dt.astimezone(UTC)
    return None


def _is_valid_http_url(url: str | None) -> bool:
    if not url:
        return False
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def normalize_news_record(
    raw: dict[str, Any],
    assume_published_as_available: bool = False,
) -> CanonicalNewsArticle | None:
    """
    Normalize a raw news record into CanonicalNewsArticle.
    Requires explicit availability evidence (available_at or first_observed_at) unless
    assume_published_as_available=True is explicitly enabled. Rejects missing/naive timestamps.
    """
    article_id = str(raw.get("article_id") or "").strip()
    headline = _sanitize_untrusted_text(raw.get("headline"))
    source_name = str(raw.get("source_name") or "").strip()
    if not article_id or not headline or not source_name:
        return None

    published_at = _parse_tz_aware_dt(raw.get("published_at"))
    first_obs = _parse_tz_aware_dt(raw.get("first_observed_at"))
    explicit_avail = _parse_tz_aware_dt(raw.get("available_at"))
    available_at = explicit_avail or first_obs or (published_at if assume_published_as_available else None)
    if published_at is None or available_at is None:
        return None
    if available_at < published_at:
        available_at = published_at

    source_url = str(raw.get("source_url")).strip() if raw.get("source_url") else None
    if source_url is not None and not _is_valid_http_url(source_url):
        return None

    return CanonicalNewsArticle(
        article_id=article_id,
        headline=headline,
        summary=_sanitize_untrusted_text(raw.get("summary")),
        source_name=source_name,
        source_url=source_url,
        published_at=published_at,
        first_observed_at=first_obs,
        available_at=available_at,
        updated_at=_parse_tz_aware_dt(raw.get("updated_at")),
        language=str(raw.get("language") or "en").lower(),
    )
