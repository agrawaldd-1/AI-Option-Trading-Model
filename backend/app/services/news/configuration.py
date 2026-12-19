import hashlib
import json
from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class NewsProvidersConfig(BaseModel):
    model_config = {"extra": "forbid"}
    external_enabled: bool = False
    offline_importer_enabled: bool = True
    allowed_languages: list[str] = Field(default_factory=lambda: ["en"])


class NewsRelevanceConfig(BaseModel):
    model_config = {"extra": "forbid"}
    topics: list[str] = Field(min_length=1)
    near_duplicate_jaccard_threshold: float = Field(gt=0.0, le=1.0)


class NewsAggregationConfig(BaseModel):
    model_config = {"extra": "forbid"}
    windows_minutes: list[int] = Field(min_length=1)
    positive_threshold: float = Field(gt=0.0, le=1.0)
    negative_threshold: float = Field(ge=-1.0, lt=0.0)


class NewsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    version: str = "1.0.0"
    underlying: str = "NIFTY"
    providers: NewsProvidersConfig
    relevance: NewsRelevanceConfig
    aggregation: NewsAggregationConfig

    @property
    def config_hash(self) -> str:
        payload = self.model_dump(mode="json")
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def load_news_config(path: Path | None = None) -> NewsConfig:
    cfg_path = path or (
        Path("/configs/news.yaml")
        if Path("/configs/news.yaml").exists()
        else Path(__file__).resolve().parents[4] / "configs" / "news.yaml"
    )
    if not cfg_path.exists():
        raise FileNotFoundError(f"News config not found at {cfg_path}")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    return NewsConfig(**raw)
