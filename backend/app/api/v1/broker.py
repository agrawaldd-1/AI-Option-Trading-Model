from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.v1.risk import SAFETY_FLAGS, require_risk_auth
from app.db.session import get_db
from app.services.broker.fyers.authentication import (
    create_fyers_login_url,
    disconnect_fyers,
    exchange_fyers_auth_code,
    get_auth_status,
    verify_fyers_connectivity,
)
from app.services.broker.fyers.health import get_broker_health

router = APIRouter(prefix="/broker", tags=["FYERS Broker (Market Data Only)"])


@router.get("/status")
def broker_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {**get_broker_health(db), **SAFETY_FLAGS}


@router.get("/auth/status")
def broker_auth_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {**get_auth_status(db), **SAFETY_FLAGS}


@router.post("/verify-connectivity")
def broker_verify_connectivity(_op: str = Depends(require_risk_auth), db: Session = Depends(get_db)) -> dict[str, Any]:
    return {**verify_fyers_connectivity(db), **SAFETY_FLAGS}


@router.get("/auth/login-url")
def broker_login_url(_op: str = Depends(require_risk_auth), db: Session = Depends(get_db)) -> dict[str, Any]:
    return {**create_fyers_login_url(db), **SAFETY_FLAGS}


@router.get("/auth/callback")
def broker_auth_callback(
    auth_code: str = Query(..., min_length=1),
    state: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return {**exchange_fyers_auth_code(db, auth_code=auth_code, state=state), **SAFETY_FLAGS}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/disconnect")
def broker_disconnect(_op: str = Depends(require_risk_auth), db: Session = Depends(get_db)) -> dict[str, Any]:
    return {**disconnect_fyers(db), **SAFETY_FLAGS}
