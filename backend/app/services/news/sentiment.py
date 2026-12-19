from app.services.news.schemas import CanonicalNewsArticle, SentimentLabel

_POS_WORDS = frozenset({
    "surge", "rally", "gain", "beats", "growth", "upgrade", "bullish", "easing",
    "cut", "dovish", "surplus", "expansion", "strong", "rebound", "record",
})
_NEG_WORDS = frozenset({
    "fall", "drop", "slump", "miss", "downgrade", "bearish", "hike", "hawkish",
    "deficit", "contraction", "weak", "crash", "crisis", "warning", "inflationary",
})


def classify_rule_based_sentiment(article: CanonicalNewsArticle) -> tuple[SentimentLabel, float | None]:
    """
    Transparent rule-based baseline sentiment classifier.
    Score in [-1.0, 1.0] is a heuristic research indicator, NOT a calibrated probability.
    """
    tokens = set(f"{article.headline} {article.summary or ''}".lower().split())
    pos_hits = sum(1 for w in _POS_WORDS if any(w in t for t in tokens))
    neg_hits = sum(1 for w in _NEG_WORDS if any(w in t for t in tokens))

    if pos_hits == 0 and neg_hits == 0:
        return "NEUTRAL", 0.0
    if pos_hits > 0 and neg_hits > 0:
        score = round((pos_hits - neg_hits) / (pos_hits + neg_hits), 4)
        if abs(score) < 0.2:
            return "MIXED", score
        return ("POSITIVE" if score > 0 else "NEGATIVE"), score
    if pos_hits > 0:
        return "POSITIVE", 1.0
    return "NEGATIVE", -1.0
