from datetime import datetime, timedelta

from app.services.events.calendar import EventsConfig
from app.services.events.schemas import CanonicalEconomicEvent, EventRiskAssessment, EventRiskLevel


def mask_future_event_fields(ev: CanonicalEconomicEvent, as_of: datetime) -> CanonicalEconomicEvent | None:
    """
    Point-in-time event visibility:
    - Schedule is visible only if schedule_known_at <= as_of (or available_at <= as_of).
    - actual_value and actual_release_at are masked as None until released & available_at <= as_of.
    """
    known_at = ev.schedule_known_at or ev.available_at
    if known_at > as_of:
        return None
    released = ev.actual_release_at is not None and ev.actual_release_at <= as_of and ev.available_at <= as_of
    return ev.model_copy(
        update={
            "actual_release_at": ev.actual_release_at if released else None,
            "actual_value": ev.actual_value if released else None,
        }
    )


def evaluate_event_risk(
    events: list[CanonicalEconomicEvent],
    as_of: datetime,
    config: EventsConfig,
    calendar_verified: bool = False,
) -> EventRiskAssessment:
    """
    Evaluate pre-event and post-event risk windows strictly point-in-time.
    An empty/unverified calendar returns UNKNOWN risk, never LOW.
    """
    if not calendar_verified and not events:
        return EventRiskAssessment(
            as_of=as_of,
            risk_level="UNKNOWN",
            coverage_status="ECONOMIC_EVENT_COVERAGE_UNKNOWN",
            reasons=["NO_VERIFIED_ECONOMIC_EVENT_CALENDAR_COVERAGE"],
        )

    visible: list[CanonicalEconomicEvent] = []
    for ev in events:
        masked = mask_future_event_fields(ev, as_of)
        if masked is not None and masked.status not in ("CANCELLED", "RESCHEDULED"):
            visible.append(masked)

    rw = config.risk_windows
    active: list[CanonicalEconomicEvent] = []
    approaching: list[CanonicalEconomicEvent] = []
    highest: EventRiskLevel = "LOW"
    reasons: list[str] = []

    rank = {"LOW": 0, "MODERATE": 1, "HIGH": 2, "CRITICAL": 3}

    for ev in visible:
        if ev.scheduled_at is None:
            continue
        pre_m = rw.high_impact_pre_minutes if ev.impact_level == "HIGH" else rw.medium_impact_pre_minutes
        post_m = rw.high_impact_post_minutes if ev.impact_level == "HIGH" else rw.medium_impact_post_minutes
        win_start = ev.scheduled_at - timedelta(minutes=pre_m)
        win_end = ev.scheduled_at + timedelta(minutes=post_m)
        app_start = ev.scheduled_at - timedelta(minutes=rw.approaching_window_minutes)

        if win_start <= as_of <= win_end:
            active.append(ev)
            lvl: EventRiskLevel = "CRITICAL" if ev.impact_level == "HIGH" else "MODERATE"
            if rank[lvl] > rank[highest]:
                highest = lvl
            reasons.append(f"active_event_window:{ev.event_name}")
        elif app_start <= as_of < win_start:
            approaching.append(ev)
            lvl_a: EventRiskLevel = "HIGH" if ev.impact_level == "HIGH" else "MODERATE"
            if rank[lvl_a] > rank[highest]:
                highest = lvl_a
            reasons.append(f"approaching_event:{ev.event_name}")

    return EventRiskAssessment(
        as_of=as_of,
        risk_level=highest,
        coverage_status="VERIFIED" if calendar_verified else "ECONOMIC_EVENT_COVERAGE_UNKNOWN",
        active_events=active,
        approaching_events=approaching,
        reasons=reasons,
    )
