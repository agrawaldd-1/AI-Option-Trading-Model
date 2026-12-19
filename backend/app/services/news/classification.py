from app.services.news.relevance import classify_relevance
from app.services.news.schemas import CanonicalNewsArticle, ImpactLevel
from app.services.news.sentiment import classify_rule_based_sentiment

_HIGH_IMPACT_TOPICS = frozenset({"MONETARY_POLICY", "INFLATION", "INDIAN_ECONOMY", "GLOBAL_MARKETS"})
_MED_IMPACT_TOPICS = frozenset({"NIFTY50", "BANKING", "IT", "ENERGY"})


def classify_article(article: CanonicalNewsArticle) -> CanonicalNewsArticle:
    rel_status, topics = classify_relevance(article)
    sent_label, sent_score = classify_rule_based_sentiment(article)

    if any(t in _HIGH_IMPACT_TOPICS for t in topics):
        impact: ImpactLevel = "HIGH"
        ev_cat = "MONETARY_POLICY" if "MONETARY_POLICY" in topics else topics[0]
    elif any(t in _MED_IMPACT_TOPICS for t in topics):
        impact = "MEDIUM"
        ev_cat = topics[0]
    else:
        impact = "LOW"
        ev_cat = "OTHER"

    return article.model_copy(
        update={
            "relevance_status": rel_status,
            "topics": topics,
            "sentiment": sent_label,
            "sentiment_score": sent_score,
            "impact_level": impact,
            "event_category": ev_cat,
        }
    )
