import hashlib
import re

from app.services.news.schemas import CanonicalNewsArticle

_STOPWORDS = frozenset({"the", "a", "an", "in", "on", "at", "to", "for", "of", "and", "or", "is", "are", "with", "as", "by"})


def _tokenize(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w for w in words if w not in _STOPWORDS and len(w) > 1}


def deduplicate_articles(
    articles: list[CanonicalNewsArticle],
    jaccard_threshold: float = 0.75,
) -> list[CanonicalNewsArticle]:
    """
    Remove exact duplicate (source_name, article_id) records and flag near-duplicate
    syndicated stories via headline token Jaccard similarity.
    """
    seen_ids: set[tuple[str, str]] = set()
    unique: list[CanonicalNewsArticle] = []
    clusters: list[tuple[str, set[str]]] = []

    for art in sorted(articles, key=lambda a: (a.available_at, a.article_id)):
        key = (art.source_name, art.article_id)
        if key in seen_ids:
            continue
        seen_ids.add(key)

        tokens = _tokenize(art.headline)
        matched_cluster: str | None = None
        for cid, c_tokens in clusters:
            union = len(tokens | c_tokens)
            if union > 0 and (len(tokens & c_tokens) / union) >= jaccard_threshold:
                matched_cluster = cid
                break

        if matched_cluster is not None:
            unique.append(art.model_copy(update={"is_near_duplicate": True, "cluster_id": matched_cluster}))
        else:
            cid = hashlib.sha256(f"{art.source_name}:{art.article_id}".encode("utf-8")).hexdigest()[:12]
            clusters.append((cid, tokens))
            unique.append(art.model_copy(update={"is_near_duplicate": False, "cluster_id": cid}))

    return unique
