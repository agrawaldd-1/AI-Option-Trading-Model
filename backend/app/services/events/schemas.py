from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

EventLifecycleStatus = Literal[
    "SCHEDULED",
    "APPROACHING",
    "ACTIVE",
    "RELEASED",
    "COMPLETED",
    "CANCELLED",
    "RESCHEDULED",
    "UNKNOWN",
]
EventRiskLevel = Literal["LOW", "MODERATE", "HIGH", "CRITICAL", "UNKNOWN"]
EventImpactLevel = Literal["LOW", "MEDIUM", "HIGH", "UNKNOWN"]


class CanonicalEconomicEvent(BaseModel):
    event_id: str
    event_name: str
    category: str = "OTHER"
    scheduled_at: datetime | None = None
    schedule_known_at: datetime | None = None
    actual_release_at: datetime | None = None
    available_at: datetime
    expected_value: str | None = None
    actual_value: str | None = None
    previous_value: str | None = None
    source: str | None = None
    impact_level: EventImpactLevel = "UNKNOWN"
    status: EventLifecycleStatus = "SCHEDULED"


class EventRiskAssessment(BaseModel):
    as_of: datetime
    risk_level: EventRiskLevel = "UNKNOWN"
    coverage_status: Literal["VERIFIED", "ECONOMIC_EVENT_COVERAGE_UNKNOWN"] = "ECONOMIC_EVENT_COVERAGE_UNKNOWN"
    active_events: list[CanonicalEconomicEvent] = Field(default_factory=list)
    approaching_events: list[CanonicalEconomicEvent] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
