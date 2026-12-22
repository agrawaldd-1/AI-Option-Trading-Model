from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.risk import SAFETY_FLAGS, require_risk_auth
from app.db.session import get_db
from app.models.backtesting import (
    BacktestBenchmarkResult,
    BacktestDataQualityReport,
    BacktestEquityPoint,
    BacktestPerformanceReport,
    BacktestRun,
    BacktestStressResult,
    BacktestTrade,
    BacktestVirtualOrder,
)
from app.services.backtesting.configuration import load_backtesting_config
from app.services.backtesting.data_loader import check_historical_execution_data_readiness
from app.services.backtesting.engine import run_backtest
from app.services.backtesting.schemas import BacktestRunRequest

router = APIRouter(prefix="/backtesting", tags=["Backtesting & Performance Analytics"])


def _get_run_or_404(db: Session, run_id: str) -> BacktestRun:
    run = db.execute(select(BacktestRun).where(BacktestRun.run_uid == run_id)).scalar_one_or_none()
    if run is None and run_id.isdigit():
        run = db.execute(select(BacktestRun).where(BacktestRun.id == int(run_id))).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=404, detail=f"Backtest run not found: {run_id}")
    return run


@router.get("/status")
def get_backtesting_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    cfg, cfg_hash = load_backtesting_config()
    readiness = check_historical_execution_data_readiness(db)
    latest = db.execute(select(BacktestRun).order_by(BacktestRun.id.desc()).limit(1)).scalar_one_or_none()
    return {
        "config_version": cfg.version,
        "config_hash": cfg_hash,
        "historical_backtest_status": readiness["historical_backtest_status"],
        "options_profitability_claimed": False,
        "latest_run": {"run_uid": latest.run_uid, "mode": latest.mode, "status": latest.status} if latest else None,
        **SAFETY_FLAGS,
    }


@router.get("/configuration")
def get_backtesting_configuration() -> dict[str, Any]:
    cfg, cfg_hash = load_backtesting_config()
    return {"config_hash": cfg_hash, "config": cfg.model_dump(mode="json"), **SAFETY_FLAGS}


@router.get("/data-readiness")
def get_backtesting_data_readiness(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {**check_historical_execution_data_readiness(db), **SAFETY_FLAGS}


@router.post("/runs")
def create_backtest_run(
    req: BacktestRunRequest,
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return run_backtest(db, req)


@router.get("/runs")
def list_backtest_runs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = list(db.execute(select(BacktestRun).order_by(BacktestRun.id.desc()).offset(offset).limit(limit)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "run_uid": r.run_uid,
                "mode": r.mode,
                "status": r.status,
                "config_version": r.config_version,
                "duration_sec": r.duration_sec,
                "peak_memory_mb": r.peak_memory_mb,
                "started_at": r.started_at.isoformat(),
                "completed_at": r.completed_at.isoformat() if r.completed_at else None,
            }
            for r in rows
        ],
        **SAFETY_FLAGS,
    }


@router.get("/runs/{run_id}")
def get_backtest_run(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    r = _get_run_or_404(db, run_id)
    return {
        "run_uid": r.run_uid,
        "mode": r.mode,
        "status": r.status,
        "config_version": r.config_version,
        "config_hash": r.config_hash,
        "manifest": r.manifest_json,
        "cancellation_requested": r.cancellation_requested,
        "error_details": r.error_details,
        "duration_sec": r.duration_sec,
        "peak_memory_mb": r.peak_memory_mb,
        **SAFETY_FLAGS,
    }


@router.get("/runs/{run_id}/trades")
def get_backtest_trades(
    run_id: str,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    r = _get_run_or_404(db, run_id)
    rows = list(
        db.execute(select(BacktestTrade).where(BacktestTrade.run_id == r.id).order_by(BacktestTrade.id.asc()).offset(offset).limit(limit))
        .scalars()
        .all()
    )
    return {
        "run_uid": r.run_uid,
        "count": len(rows),
        "items": [
            {
                "trade_uid": t.trade_uid,
                "strategy_name": t.strategy_name,
                "contract_symbol": t.contract_symbol,
                "lots": t.lots,
                "quantity": t.quantity,
                "entry_price": t.entry_price,
                "exit_price": t.exit_price,
                "charges_inr": t.charges_inr,
                "slippage_inr": t.slippage_inr,
                "net_pnl_inr": t.net_pnl_inr,
                "status": t.status,
                "exit_reason": t.exit_reason,
            }
            for t in rows
        ],
        **SAFETY_FLAGS,
    }


@router.get("/runs/{run_id}/orders")
def get_backtest_orders(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    r = _get_run_or_404(db, run_id)
    rows = list(db.execute(select(BacktestVirtualOrder).where(BacktestVirtualOrder.run_id == r.id)).scalars().all())
    return {
        "run_uid": r.run_uid,
        "count": len(rows),
        "items": [
            {
                "order_uid": o.order_uid,
                "contract_symbol": o.contract_symbol,
                "side": o.side,
                "requested_qty": o.requested_qty,
                "status": o.status,
                "rejection_reason": o.rejection_reason,
            }
            for o in rows
        ],
        **SAFETY_FLAGS,
    }


@router.get("/runs/{run_id}/equity")
def get_backtest_equity(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    r = _get_run_or_404(db, run_id)
    pts = list(db.execute(select(BacktestEquityPoint).where(BacktestEquityPoint.run_id == r.id).order_by(BacktestEquityPoint.id.asc())).scalars().all())
    return {
        "run_uid": r.run_uid,
        "points": [{"timestamp": p.timestamp.isoformat(), "equity": p.equity, "drawdown_pct": p.drawdown_pct} for p in pts],
        **SAFETY_FLAGS,
    }


@router.get("/runs/{run_id}/drawdown")
def get_backtest_drawdown(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    r = _get_run_or_404(db, run_id)
    pts = list(db.execute(select(BacktestEquityPoint).where(BacktestEquityPoint.run_id == r.id)).scalars().all())
    max_dd = max((p.drawdown_pct for p in pts), default=None)
    return {"run_uid": r.run_uid, "max_drawdown_pct": max_dd, "points_count": len(pts), **SAFETY_FLAGS}


@router.get("/runs/{run_id}/performance")
def get_backtest_performance(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    r = _get_run_or_404(db, run_id)
    rep = db.execute(select(BacktestPerformanceReport).where(BacktestPerformanceReport.run_id == r.id).limit(1)).scalar_one_or_none()
    return {"run_uid": r.run_uid, "metrics": rep.metrics_json if rep else {}, **SAFETY_FLAGS}


@router.get("/runs/{run_id}/breakdown")
def get_backtest_breakdown(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    r = _get_run_or_404(db, run_id)
    rep = db.execute(select(BacktestPerformanceReport).where(BacktestPerformanceReport.run_id == r.id).limit(1)).scalar_one_or_none()
    return {"run_uid": r.run_uid, "breakdown": rep.breakdown_json if rep else {}, **SAFETY_FLAGS}


@router.get("/runs/{run_id}/benchmarks")
def get_backtest_benchmarks(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    r = _get_run_or_404(db, run_id)
    rows = list(db.execute(select(BacktestBenchmarkResult).where(BacktestBenchmarkResult.run_id == r.id)).scalars().all())
    return {"run_uid": r.run_uid, "items": [b.metrics_json for b in rows], **SAFETY_FLAGS}


@router.get("/runs/{run_id}/stress-tests")
def get_backtest_stress_tests(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    r = _get_run_or_404(db, run_id)
    rows = list(db.execute(select(BacktestStressResult).where(BacktestStressResult.run_id == r.id)).scalars().all())
    return {"run_uid": r.run_uid, "items": [s.result_json for s in rows], **SAFETY_FLAGS}


@router.get("/runs/{run_id}/quality")
def get_backtest_quality(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    r = _get_run_or_404(db, run_id)
    dq = db.execute(select(BacktestDataQualityReport).where(BacktestDataQualityReport.run_id == r.id).limit(1)).scalar_one_or_none()
    return {"run_uid": r.run_uid, "readiness_status": dq.readiness_status if dq else "UNKNOWN", "report": dq.report_json if dq else {}, **SAFETY_FLAGS}


@router.post("/runs/{run_id}/cancel")
def cancel_backtest_run(
    run_id: str,
    _op: str = Depends(require_risk_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    r = _get_run_or_404(db, run_id)
    r.cancellation_requested = True
    if r.status == "RUNNING":
        r.status = "CANCELLED"
    db.commit()
    return {"run_uid": r.run_uid, "status": r.status, "cancellation_requested": True, **SAFETY_FLAGS}
