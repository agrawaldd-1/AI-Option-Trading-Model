from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.risk import RiskKillSwitchEvent, RiskKillSwitchState

KILL_SWITCH_STATES = (
    "ACTIVE",
    "BLOCKED",
    "MANUAL_HALT",
    "DAILY_LOSS_HALT",
    "DRAWDOWN_HALT",
    "DATA_QUALITY_HALT",
    "SYSTEM_ERROR_HALT",
)


def get_kill_switch_state(db: Session, account_uid: str) -> RiskKillSwitchState:
    ks = db.execute(
        select(RiskKillSwitchState).where(RiskKillSwitchState.account_uid == account_uid)
    ).scalar_one_or_none()
    if ks is None:
        ks = RiskKillSwitchState(
            account_uid=account_uid,
            state="ACTIVE",
            reason="Default active",
            updated_by="SYSTEM",
        )
        db.add(ks)
        db.commit()
        db.refresh(ks)
    return ks


def check_kill_switch(db: Session, account_uid: str) -> tuple[bool, list[str], str]:
    ks = get_kill_switch_state(db, account_uid)
    if ks.state != "ACTIVE":
        return False, [f"KILL_SWITCH_{ks.state}"], ks.state
    return True, [], ks.state


def trigger_kill_switch_halt(
    db: Session,
    *,
    account_uid: str,
    new_state: str,
    reason: str,
    authorized_by: str,
) -> RiskKillSwitchState:
    if new_state not in KILL_SWITCH_STATES or new_state == "ACTIVE":
        raise ValueError(f"Invalid halt state: {new_state}")
    ks = get_kill_switch_state(db, account_uid)
    prev = ks.state
    ks.state = new_state
    ks.reason = reason
    ks.updated_by = authorized_by
    ks.updated_at = datetime.now(timezone.utc)
    db.add(
        RiskKillSwitchEvent(
            account_uid=account_uid,
            previous_state=prev,
            new_state=new_state,
            action="HALT",
            reason=reason,
            authorized_by=authorized_by,
        )
    )
    db.commit()
    db.refresh(ks)
    return ks


def reset_kill_switch(
    db: Session,
    *,
    account_uid: str,
    reason: str,
    authorized_by: str,
) -> RiskKillSwitchState:
    if not authorized_by or authorized_by == "SYSTEM":
        raise ValueError("Kill switch reset requires explicit authorized operator")
    ks = get_kill_switch_state(db, account_uid)
    prev = ks.state
    ks.state = "ACTIVE"
    ks.reason = reason
    ks.updated_by = authorized_by
    ks.updated_at = datetime.now(timezone.utc)
    db.add(
        RiskKillSwitchEvent(
            account_uid=account_uid,
            previous_state=prev,
            new_state="ACTIVE",
            action="RESET",
            reason=reason,
            authorized_by=authorized_by,
        )
    )
    db.commit()
    db.refresh(ks)
    return ks
