import hashlib
import json
from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class EventRiskWindowsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    high_impact_pre_minutes: int = Field(ge=15, le=1440)
    high_impact_post_minutes: int = Field(ge=5, le=720)
    medium_impact_pre_minutes: int = Field(ge=10, le=720)
    medium_impact_post_minutes: int = Field(ge=5, le=360)
    approaching_window_minutes: int = Field(ge=30, le=2880)


class EventsConfig(BaseModel):
    model_config = {"extra": "forbid"}
    version: str = "1.0.0"
    underlying: str = "NIFTY"
    categories: list[str] = Field(min_length=1)
    risk_windows: EventRiskWindowsConfig

    @property
    def config_hash(self) -> str:
        payload = self.model_dump(mode="json")
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def load_events_config(path: Path | None = None) -> EventsConfig:
    cfg_path = path or (
        Path("/configs/events.yaml")
        if Path("/configs/events.yaml").exists()
        else Path(__file__).resolve().parents[4] / "configs" / "events.yaml"
    )
    if not cfg_path.exists():
        raise FileNotFoundError(f"Events config not found at {cfg_path}")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    return EventsConfig(**raw)
