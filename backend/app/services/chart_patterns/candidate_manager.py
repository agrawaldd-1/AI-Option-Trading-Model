import hashlib

from app.services.chart_patterns.base import ChartAnchorRecord, ChartPatternResult


def build_pattern_uid(
    instrument: str,
    timeframe: str,
    pattern_type: str,
    anchors: list[ChartAnchorRecord],
    config_hash: str,
    pattern_version: str,
) -> str:
    anchor_sig = ",".join(f"{a.role}:{a.pivot_timestamp.isoformat()}" for a in anchors)
    anchor_hash = hashlib.sha256(anchor_sig.encode("utf-8")).hexdigest()[:16]
    return f"{instrument}:{timeframe}:{pattern_type}:{pattern_version}:{config_hash}:{anchor_hash}"


class CandidateManager:
    """Tracks active/historical chart pattern candidates and enforces stable deduplication."""

    def __init__(self) -> None:
        self._seen_uids: set[str] = set()
        self._active: list[ChartPatternResult] = []

    def is_duplicate(self, uid: str) -> bool:
        return uid in self._seen_uids

    def register(self, pat: ChartPatternResult) -> bool:
        if pat.pattern_uid in self._seen_uids:
            return False
        self._seen_uids.add(pat.pattern_uid)
        self._active.append(pat)
        return True

    @property
    def active(self) -> list[ChartPatternResult]:
        return self._active

    @active.setter
    def active(self, items: list[ChartPatternResult]) -> None:
        self._active = items
