from app.services.news.schemas import CanonicalNewsArticle, RelevanceStatus

_TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "NIFTY50": ("nifty", "nifty 50", "nse", "sensex", "indian equities"),
    "MONETARY_POLICY": ("rbi", "reserve bank", "repo rate", "monetary policy", "mpc", "governor"),
    "INFLATION": ("cpi", "wpi", "inflation", "food prices", "core inflation"),
    "INDIAN_ECONOMY": ("india gdp", "fiscal deficit", "union budget", "pmi", "gst", "iip", "indian economy"),
    "BANKING": ("bank nifty", "hdfc bank", "icici", "sbi", "npa", "credit growth", "banking"),
    "IT": ("infosys", "tcs", "wipro", "hcl", "it sector", "tech"),
    "ENERGY": ("reliance", "ongc", "crude oil", "brent", "energy"),
    "AUTO": ("maruti", "tata motors", "auto sales", "ev"),
    "PHARMA": ("sun pharma", "dr reddy", "cipla", "usfda", "pharma"),
    "GLOBAL_MARKETS": ("fed", "fomc", "us treasury", "nasdaq", "s&p 500", "ecb", "global markets"),
}


def classify_relevance(article: CanonicalNewsArticle) -> tuple[RelevanceStatus, list[str]]:
    text = f"{article.headline} {article.summary or ''}".lower()
    matched: list[str] = []
    for topic, kws in _TOPIC_KEYWORDS.items():
        if any(kw in text for kw in kws):
            matched.append(topic)
    if matched:
        return "RELEVANT", matched
    return "IRRELEVANT", ["OTHER"]
