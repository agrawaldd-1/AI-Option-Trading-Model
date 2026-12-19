import uuid
from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal, get_db
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.options_analysis import (
    OptionChainAnalysis,
    OptionChainSnapshot,
    OptionContractDerivedMetric,
    OptionsComputationJob,
    OptionsQualityReport,
)
from app.repositories.options_analysis import OptionsAnalysisRepository
from app.market_data.services.normalization import to_ist
from app.services.options.base import OperatingMode
from app.services.options.chain_builder import build_chain_snapshot, build_eod_contract
from app.services.options.configuration import (
    load_contract_selection_config,
    load_options_analysis_config,
)
from app.services.options.contract_selector import select_best_across_snapshots, select_option_contract
from app.services.options.engine import enrich_and_analyze_chain
from app.services.options.expiry_calendar import classify_expiry_from_recorded_expiries
from app.services.options.historical_access import (
    get_point_in_time_eod_date,
    get_point_in_time_spot_price,
)
from app.services.options.historical_replay import run_options_historical_replay
from app.services.options.schemas import ContractSelectionResponse

router = APIRouter(prefix="/options", tags=["Options Chain & Selection"])


class OptionsComputeRequest(BaseModel):
    underlying: str = "NIFTY"
    max_sessions: int | None = Field(default=None, ge=1, le=2000)


class SelectContractRequest(BaseModel):
    underlying: str = "NIFTY"
    requested_option_type: Literal["CE", "PE"]
    decision_timestamp: datetime
    expiry: date | None = None
    operating_mode: OperatingMode = "HISTORICAL_EOD_RESEARCH"
    account_capital: float | None = Field(default=None, gt=0.0)
    max_candidates: int = Field(default=10, ge=1, le=50)


def _bg_options_replay(req: OptionsComputeRequest) -> None:
    db = SessionLocal()
    try:
        run_options_historical_replay(db=db, underlying=req.underlying, max_sessions=req.max_sessions)
    except Exception:
        pass
    finally:
        db.close()


def _resolve_snapshot_row(
    db: Session,
    underlying: str,
    trading_date: date | None,
    expiry: date | None,
    as_of_timestamp: datetime | None,
    configuration_version: str,
    dataset_version: str | None = None,
) -> OptionChainSnapshot | None:
    stmt = select(OptionChainSnapshot).where(
        OptionChainSnapshot.underlying == underlying,
        OptionChainSnapshot.configuration_version == configuration_version,
    )
    if dataset_version is not None:
        stmt = stmt.where(OptionChainSnapshot.dataset_version == dataset_version)
    if as_of_timestamp is not None:
        stmt = stmt.where(OptionChainSnapshot.available_at <= as_of_timestamp)
    if trading_date is not None:
        stmt = stmt.where(OptionChainSnapshot.trading_date == trading_date)
    if expiry is not None:
        stmt = stmt.where(OptionChainSnapshot.expiry == expiry)
    stmt = stmt.order_by(OptionChainSnapshot.trading_date.desc(), OptionChainSnapshot.expiry.asc()).limit(1)
    return db.execute(stmt).scalar_one_or_none()


@router.get("/coverage")
def get_options_coverage(
    underlying: str = "NIFTY",
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    raw_cnt = db.execute(
        select(func.count(MarketCandle.id))
        .join(Instrument, Instrument.id == MarketCandle.instrument_id)
        .where(Instrument.instrument_type == "OPTION", Instrument.underlying == underlying, MarketCandle.timeframe == "1d")
    ).scalar_one()
    snap_flt = [
        OptionChainSnapshot.underlying == underlying,
        OptionChainSnapshot.configuration_version == configuration_version,
    ]
    if dataset_version is not None:
        snap_flt.append(OptionChainSnapshot.dataset_version == dataset_version)
    snap_cnt = db.execute(select(func.count(OptionChainSnapshot.id)).where(*snap_flt)).scalar_one()
    complete_cnt = db.execute(
        select(func.count(OptionChainSnapshot.id)).where(*snap_flt, OptionChainSnapshot.coverage_status == "COMPLETE")
    ).scalar_one()
    partial_cnt = db.execute(
        select(func.count(OptionChainSnapshot.id)).where(*snap_flt, OptionChainSnapshot.coverage_status == "PARTIAL")
    ).scalar_one()
    unknown_cnt = db.execute(
        select(func.count(OptionChainSnapshot.id)).where(*snap_flt, OptionChainSnapshot.coverage_status == "UNKNOWN")
    ).scalar_one()
    unavail_cnt = db.execute(
        select(func.count(OptionChainSnapshot.id)).where(*snap_flt, OptionChainSnapshot.coverage_status == "UNAVAILABLE")
    ).scalar_one()
    min_max = db.execute(
        select(func.min(OptionChainSnapshot.trading_date), func.max(OptionChainSnapshot.trading_date)).where(*snap_flt)
    ).one()
    return {
        "underlying": underlying,
        "configuration_version": configuration_version,
        "dataset_version": dataset_version,
        "operating_mode": "HISTORICAL_EOD_RESEARCH",
        "live_quotes_available": False,
        "raw_eod_records": int(raw_cnt),
        "reconstructed_snapshots": int(snap_cnt),
        "complete_chains": int(complete_cnt),
        "partial_chains": int(partial_cnt),
        "unknown_chains": int(unknown_cnt),
        "unavailable_chains": int(unavail_cnt),
        "earliest_trading_date": min_max[0].isoformat() if min_max[0] else None,
        "latest_trading_date": min_max[1].isoformat() if min_max[1] else None,
    }


@router.get("/expiries")
def get_options_expiries(
    underlying: str = "NIFTY",
    trading_date: date | None = None,
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(OptionChainSnapshot.expiry).where(
        OptionChainSnapshot.underlying == underlying,
        OptionChainSnapshot.configuration_version == configuration_version,
    )
    if dataset_version is not None:
        stmt = stmt.where(OptionChainSnapshot.dataset_version == dataset_version)
    if trading_date is not None:
        stmt = stmt.where(OptionChainSnapshot.trading_date == trading_date)
    if as_of_timestamp is not None:
        stmt = stmt.where(OptionChainSnapshot.available_at <= as_of_timestamp)
    expiries = sorted(set(db.execute(stmt).scalars().all()))
    return {
        "underlying": underlying,
        "configuration_version": configuration_version,
        "count": len(expiries),
        "items": [
            {"expiry": e.isoformat(), "classification": classify_expiry_from_recorded_expiries(e, expiries)}
            for e in expiries
        ],
    }


@router.get("/chain")
def get_options_chain(
    underlying: str = "NIFTY",
    trading_date: date | None = None,
    expiry: date | None = None,
    option_type: Literal["CE", "PE"] | None = None,
    min_strike: float | None = None,
    max_strike: float | None = None,
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    snap = _resolve_snapshot_row(
        db, underlying, trading_date, expiry, as_of_timestamp, configuration_version, dataset_version
    )
    if snap is None:
        return {
            "snapshot": None,
            "operating_mode": "HISTORICAL_EOD_RESEARCH",
            "items": [],
        }

    q = (
        select(
            Instrument.id,
            Instrument.provider_instrument_id,
            Instrument.strike_price,
            Instrument.option_type,
            Instrument.lot_size,
            MarketCandle.open,
            MarketCandle.high,
            MarketCandle.low,
            MarketCandle.close,
            MarketCandle.settlement_price,
            MarketCandle.volume,
            MarketCandle.open_interest,
            MarketCandle.tradability_status,
            OptionContractDerivedMetric.abs_oi_change,
            OptionContractDerivedMetric.pct_oi_change,
            OptionContractDerivedMetric.buildup_classification,
            OptionContractDerivedMetric.moneyness_region,
            OptionContractDerivedMetric.implied_volatility,
            OptionContractDerivedMetric.iv_status,
            OptionContractDerivedMetric.delta,
            OptionContractDerivedMetric.gamma,
            OptionContractDerivedMetric.theta_per_day,
            OptionContractDerivedMetric.vega_per_pct,
        )
        .join(Instrument, Instrument.id == OptionContractDerivedMetric.instrument_id)
        .join(
            MarketCandle,
            (MarketCandle.instrument_id == Instrument.id)
            & (MarketCandle.timeframe == "1d")
            & (func.date(func.timezone("Asia/Kolkata", MarketCandle.timestamp)) == snap.trading_date),
        )
        .where(OptionContractDerivedMetric.snapshot_db_id == snap.id)
    )
    if option_type:
        q = q.where(OptionContractDerivedMetric.option_type == option_type)
    if min_strike is not None:
        q = q.where(OptionContractDerivedMetric.strike_price >= min_strike)
    if max_strike is not None:
        q = q.where(OptionContractDerivedMetric.strike_price <= max_strike)
    q = q.order_by(OptionContractDerivedMetric.strike_price.asc(), OptionContractDerivedMetric.option_type.asc())

    rows = db.execute(q).all()
    items = []
    for r in rows:
        vol = int(r[10])
        tradable = vol > 0 and r[12] != "NO_TRADES"
        items.append(
            {
                "instrument_id": r[0],
                "provider_instrument_id": r[1],
                "strike": float(r[2]),
                "option_type": r[3],
                "lot_size": r[4],
                "last_traded_price": float(r[8]) if tradable else None,
                "open": float(r[5]),
                "high": float(r[6]),
                "low": float(r[7]),
                "close": float(r[8]),
                "settlement_price": float(r[9]) if r[9] is not None else None,
                "bid_price": None,
                "ask_price": None,
                "volume": vol,
                "open_interest": int(r[11]) if r[11] is not None else None,
                "change_in_open_interest": r[13],
                "pct_oi_change": r[14],
                "buildup_classification": r[15],
                "moneyness_region": r[16],
                "implied_volatility": r[17],
                "iv_status": r[18],
                "delta": r[19],
                "gamma": r[20],
                "theta": r[21],
                "vega": r[22],
                "tradability_status": r[12],
            }
        )

    return {
        "snapshot": {
            "snapshot_id": snap.snapshot_id,
            "underlying": snap.underlying,
            "trading_date": snap.trading_date.isoformat(),
            "expiry": snap.expiry.isoformat(),
            "operating_mode": snap.operating_mode,
            "spot_price": float(snap.spot_price) if snap.spot_price is not None else None,
            "coverage_status": snap.coverage_status,
            "ce_count": snap.ce_count,
            "pe_count": snap.pe_count,
            "strike_count": snap.strike_count,
            "available_at": snap.available_at.isoformat(),
            "configuration_version": snap.configuration_version,
            "dataset_version": snap.dataset_version,
        },
        "count": len(items),
        "items": items,
    }


@router.get("/contracts")
def get_options_contracts(
    underlying: str = "NIFTY",
    expiry: date | None = None,
    option_type: Literal["CE", "PE"] | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Instrument).where(Instrument.instrument_type == "OPTION", Instrument.underlying == underlying)
    if expiry:
        stmt = stmt.where(Instrument.expiry_date == expiry)
    if option_type:
        stmt = stmt.where(Instrument.option_type == option_type)
    rows = list(db.execute(stmt.order_by(Instrument.expiry_date.asc(), Instrument.strike_price.asc()).limit(limit)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "instrument_id": r.id,
                "provider_instrument_id": r.provider_instrument_id,
                "symbol": r.symbol,
                "expiry": r.expiry_date.isoformat() if r.expiry_date else None,
                "strike": float(r.strike_price) if r.strike_price is not None else None,
                "option_type": r.option_type,
                "lot_size": r.lot_size,
                "metadata_source": r.metadata_source,
            }
            for r in rows
        ],
    }


@router.get("/contracts/{instrument_id}")
def get_option_contract_detail(
    instrument_id: int,
    as_of_timestamp: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inst = db.get(Instrument, instrument_id)
    if inst is None or inst.instrument_type != "OPTION":
        raise HTTPException(status_code=404, detail="Option contract not found.")
    stmt = select(OptionContractDerivedMetric).where(OptionContractDerivedMetric.instrument_id == instrument_id)
    if as_of_timestamp is not None:
        stmt = stmt.where(OptionContractDerivedMetric.available_at <= as_of_timestamp)
    metrics = list(db.execute(stmt.order_by(OptionContractDerivedMetric.trading_date.desc()).limit(60)).scalars().all())
    return {
        "contract": {
            "instrument_id": inst.id,
            "provider_instrument_id": inst.provider_instrument_id,
            "underlying": inst.underlying,
            "expiry": inst.expiry_date.isoformat() if inst.expiry_date else None,
            "strike": float(inst.strike_price) if inst.strike_price is not None else None,
            "option_type": inst.option_type,
            "lot_size": inst.lot_size,
        },
        "history_count": len(metrics),
        "history": [
            {
                "trading_date": m.trading_date.isoformat(),
                "available_at": m.available_at.isoformat(),
                "abs_oi_change": m.abs_oi_change,
                "buildup_classification": m.buildup_classification,
                "moneyness_region": m.moneyness_region,
                "implied_volatility": m.implied_volatility,
                "delta": m.delta,
                "gamma": m.gamma,
                "theta_per_day": m.theta_per_day,
                "vega_per_pct": m.vega_per_pct,
            }
            for m in metrics
        ],
    }


def _get_analysis_row(
    db: Session,
    underlying: str,
    trading_date: date | None,
    expiry: date | None,
    as_of_timestamp: datetime | None,
    configuration_version: str,
    dataset_version: str | None = None,
) -> OptionChainAnalysis | None:
    stmt = select(OptionChainAnalysis).where(
        OptionChainAnalysis.underlying == underlying,
        OptionChainAnalysis.configuration_version == configuration_version,
    )
    if dataset_version is not None:
        stmt = stmt.where(OptionChainAnalysis.dataset_version == dataset_version)
    if as_of_timestamp is not None:
        stmt = stmt.where(OptionChainAnalysis.available_at <= as_of_timestamp)
    if trading_date is not None:
        stmt = stmt.where(OptionChainAnalysis.trading_date == trading_date)
    if expiry is not None:
        stmt = stmt.where(OptionChainAnalysis.expiry == expiry)
    return db.execute(stmt.order_by(OptionChainAnalysis.trading_date.desc(), OptionChainAnalysis.expiry.asc()).limit(1)).scalar_one_or_none()


@router.get("/analysis")
def get_options_analysis(
    underlying: str = "NIFTY",
    trading_date: date | None = None,
    expiry: date | None = None,
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _get_analysis_row(db, underlying, trading_date, expiry, as_of_timestamp, configuration_version, dataset_version)
    if row is None:
        return {"item": None}
    return {
        "item": {
            "trading_date": row.trading_date.isoformat(),
            "expiry": row.expiry.isoformat(),
            "available_at": row.available_at.isoformat(),
            "configuration_version": row.configuration_version,
            "dataset_version": row.dataset_version,
            "total_call_oi": row.total_call_oi,
            "total_put_oi": row.total_put_oi,
            "pcr_oi": row.pcr_oi,
            "pcr_volume": row.pcr_volume,
            "near_atm_pcr_oi": row.near_atm_pcr_oi,
            "pcr_oi_change": row.pcr_oi_change,
            "max_pain_strike": float(row.max_pain_strike) if row.max_pain_strike is not None else None,
            "max_pain_status": row.max_pain_status,
            "atm_iv": row.atm_iv,
            "expected_move_points": row.expected_move_points,
            "concentration": row.concentration_json,
            "iv_surface": row.iv_surface_json,
        }
    }


@router.get("/pcr")
def get_options_pcr(
    underlying: str = "NIFTY",
    expiry: date | None = None,
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    limit: int = Query(default=60, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(OptionChainAnalysis).where(
        OptionChainAnalysis.underlying == underlying,
        OptionChainAnalysis.configuration_version == configuration_version,
    )
    if dataset_version is not None:
        stmt = stmt.where(OptionChainAnalysis.dataset_version == dataset_version)
    if expiry:
        stmt = stmt.where(OptionChainAnalysis.expiry == expiry)
    if as_of_timestamp:
        stmt = stmt.where(OptionChainAnalysis.available_at <= as_of_timestamp)
    rows = list(db.execute(stmt.order_by(OptionChainAnalysis.trading_date.desc()).limit(limit)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "trading_date": r.trading_date.isoformat(),
                "expiry": r.expiry.isoformat(),
                "pcr_oi": r.pcr_oi,
                "pcr_volume": r.pcr_volume,
                "near_atm_pcr_oi": r.near_atm_pcr_oi,
                "pcr_oi_change": r.pcr_oi_change,
                "dataset_version": r.dataset_version,
            }
            for r in rows
        ],
    }


@router.get("/max-pain")
def get_options_max_pain(
    underlying: str = "NIFTY",
    trading_date: date | None = None,
    expiry: date | None = None,
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _get_analysis_row(db, underlying, trading_date, expiry, as_of_timestamp, configuration_version, dataset_version)
    if row is None:
        return {"max_pain_strike": None, "status": "UNAVAILABLE", "payout_curve": []}
    return {
        "trading_date": row.trading_date.isoformat(),
        "expiry": row.expiry.isoformat(),
        "max_pain_strike": float(row.max_pain_strike) if row.max_pain_strike is not None else None,
        "status": row.max_pain_status,
        "dataset_version": row.dataset_version,
        "payout_curve": row.max_pain_curve_json,
    }


@router.get("/oi-distribution")
def get_options_oi_distribution(
    underlying: str = "NIFTY",
    trading_date: date | None = None,
    expiry: date | None = None,
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _get_analysis_row(db, underlying, trading_date, expiry, as_of_timestamp, configuration_version, dataset_version)
    if row is None:
        return {"concentration": None}
    return {
        "trading_date": row.trading_date.isoformat(),
        "expiry": row.expiry.isoformat(),
        "total_call_oi": row.total_call_oi,
        "total_put_oi": row.total_put_oi,
        "dataset_version": row.dataset_version,
        "concentration": row.concentration_json,
    }


@router.get("/iv-surface")
def get_options_iv_surface(
    underlying: str = "NIFTY",
    trading_date: date | None = None,
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(OptionChainAnalysis).where(
        OptionChainAnalysis.underlying == underlying,
        OptionChainAnalysis.configuration_version == configuration_version,
    )
    if dataset_version is not None:
        stmt = stmt.where(OptionChainAnalysis.dataset_version == dataset_version)
    if as_of_timestamp:
        stmt = stmt.where(OptionChainAnalysis.available_at <= as_of_timestamp)
    if trading_date:
        stmt = stmt.where(OptionChainAnalysis.trading_date == trading_date)
    else:
        latest_d = db.execute(stmt.with_only_columns(func.max(OptionChainAnalysis.trading_date))).scalar_one()
        if latest_d:
            stmt = stmt.where(OptionChainAnalysis.trading_date == latest_d)
    rows = list(db.execute(stmt.order_by(OptionChainAnalysis.expiry.asc())).scalars().all())
    return {
        "count": len(rows),
        "term_structure": [
            {
                "expiry": r.expiry.isoformat(),
                "atm_iv": r.atm_iv,
                "expected_move_points": r.expected_move_points,
                "iv_surface": r.iv_surface_json,
                "dataset_version": r.dataset_version,
            }
            for r in rows
        ],
    }


@router.get("/greeks")
def get_options_greeks(
    underlying: str = "NIFTY",
    trading_date: date | None = None,
    expiry: date | None = None,
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    snap = _resolve_snapshot_row(
        db, underlying, trading_date, expiry, as_of_timestamp, configuration_version, dataset_version
    )
    if snap is None:
        return {"count": 0, "items": []}
    rows = list(
        db.execute(
            select(OptionContractDerivedMetric)
            .where(OptionContractDerivedMetric.snapshot_db_id == snap.id)
            .order_by(OptionContractDerivedMetric.strike_price.asc(), OptionContractDerivedMetric.option_type.asc())
        )
        .scalars()
        .all()
    )
    return {
        "trading_date": snap.trading_date.isoformat(),
        "expiry": snap.expiry.isoformat(),
        "count": len(rows),
        "items": [
            {
                "instrument_id": m.instrument_id,
                "strike": float(m.strike_price),
                "option_type": m.option_type,
                "implied_volatility": m.implied_volatility,
                "iv_status": m.iv_status,
                "delta": m.delta,
                "gamma": m.gamma,
                "theta_per_day": m.theta_per_day,
                "vega_per_pct": m.vega_per_pct,
                "pricing_model": m.pricing_model,
            }
            for m in rows
        ],
    }


@router.get("/quality")
def get_options_quality(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(OptionsQualityReport).order_by(OptionsQualityReport.id.desc()).limit(20)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "job_id": r.job_id,
                "total_snapshots": r.total_snapshots,
                "complete_chains": r.complete_chains,
                "partial_chains": r.partial_chains,
                "duplicate_snapshots": r.duplicate_snapshots,
                "timestamp_violations": r.timestamp_violations,
                "quality_audit_status": r.quality_audit_status,
            }
            for r in rows
        ],
    }


@router.get("/jobs")
def get_options_jobs(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(OptionsComputationJob).order_by(OptionsComputationJob.id.desc()).limit(20)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "batch_id": r.batch_id,
                "underlying": r.underlying,
                "status": r.job_status,
                "processed_sessions": r.processed_sessions,
                "processed_contracts": r.processed_contracts,
                "reconstructed_snapshots": r.reconstructed_snapshots,
                "computation_duration": r.computation_duration,
                "peak_memory_mb": r.peak_memory_mb,
            }
            for r in rows
        ],
    }


@router.post("/compute", status_code=202)
def compute_options_analysis(
    req: OptionsComputeRequest,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    background_tasks.add_task(_bg_options_replay, req)
    return {"status": "ACCEPTED", "underlying": req.underlying}


@router.post("/jobs/{job_id}/cancel")
def cancel_options_job(job_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    j = db.get(OptionsComputationJob, job_id)
    if j is None:
        raise HTTPException(status_code=404, detail="Options computation job not found.")
    if j.job_status == "RUNNING":
        j.job_status = "CANCELLED"
        db.commit()
    return {"id": j.id, "status": j.job_status}


@router.post("/select-contract", response_model=ContractSelectionResponse)
def select_contract_endpoint(
    req: SelectContractRequest,
    db: Session = Depends(get_db),
) -> ContractSelectionResponse:
    opt_cfg = load_options_analysis_config()
    sel_cfg = load_contract_selection_config()

    if req.operating_mode == "LIVE_QUOTE_ANALYSIS" and not opt_cfg.operating_modes.live_quote_enabled:
        return ContractSelectionResponse(
            selection_status="DATA_UNAVAILABLE",
            operating_mode="LIVE_QUOTE_ANALYSIS",
            underlying=req.underlying,
            requested_option_type=req.requested_option_type,
            decision_timestamp=req.decision_timestamp,
            rejection_reasons=["LIVE_QUOTE_MODE_DISABLED_FYERS_DEFERRED"],
            confidence_probability=None,
            configuration_version=sel_cfg.version,
            execution_authorized=False,
        )

    t_date, is_lagged = get_point_in_time_eod_date(db, req.underlying, req.decision_timestamp, opt_cfg)
    if t_date is None:
        return ContractSelectionResponse(
            selection_status="DATA_UNAVAILABLE",
            operating_mode=req.operating_mode,
            underlying=req.underlying,
            requested_option_type=req.requested_option_type,
            decision_timestamp=req.decision_timestamp,
            rejection_reasons=["NO_EOD_SNAPSHOT_AVAILABLE_AT_DECISION_TIME"],
            confidence_probability=None,
            configuration_version=sel_cfg.version,
            execution_authorized=False,
        )

    decision_date_ist = to_ist(req.decision_timestamp).date()
    if req.expiry is not None:
        expiries_to_eval = [req.expiry]
    else:
        expiries_to_eval = sorted(
            set(
                db.execute(
                    select(OptionChainSnapshot.expiry).where(
                        OptionChainSnapshot.underlying == req.underlying,
                        OptionChainSnapshot.trading_date == t_date,
                        OptionChainSnapshot.expiry >= decision_date_ist,
                        OptionChainSnapshot.configuration_version == opt_cfg.version,
                    )
                )
                .scalars()
                .all()
            )
        )
        expiries_to_eval = [
            e for e in expiries_to_eval if (e - decision_date_ist).days <= sel_cfg.eligibility.max_days_to_expiry
        ]
        if not expiries_to_eval:
            return ContractSelectionResponse(
                selection_status="NO_ELIGIBLE_CONTRACT",
                operating_mode=req.operating_mode,
                underlying=req.underlying,
                requested_option_type=req.requested_option_type,
                decision_timestamp=req.decision_timestamp,
                rejection_reasons=["NO_UNEXPIRED_CHAIN_AVAILABLE"],
                confidence_probability=None,
                configuration_version=sel_cfg.version,
                execution_authorized=False,
            )

    spot_price, spot_avail = get_point_in_time_spot_price(db, "NSE:NIFTY50-INDEX", t_date, req.decision_timestamp)
    raw_rows = list(
        db.execute(
            select(
                Instrument.id,
                Instrument.provider_instrument_id,
                Instrument.expiry_date,
                Instrument.strike_price,
                Instrument.option_type,
                MarketCandle.timestamp,
                MarketCandle.open,
                MarketCandle.high,
                MarketCandle.low,
                MarketCandle.close,
                MarketCandle.settlement_price,
                MarketCandle.volume,
                MarketCandle.open_interest,
                MarketCandle.quality_status,
                MarketCandle.tradability_status,
                MarketCandle.source_version,
            )
            .join(Instrument, Instrument.id == MarketCandle.instrument_id)
            .where(
                Instrument.instrument_type == "OPTION",
                Instrument.underlying == req.underlying,
                Instrument.expiry_date.in_(expiries_to_eval),
                MarketCandle.timeframe == "1d",
                func.date(func.timezone("Asia/Kolkata", MarketCandle.timestamp)) == t_date,
                MarketCandle.quality_status == "VALID",
            )
        ).all()
    )

    by_exp: dict[date, list[Any]] = {}
    for r in raw_rows:
        c_obj = build_eod_contract(
            underlying=req.underlying,
            instrument_id=int(r[0]),
            provider_instrument_id=r[1],
            expiry=r[2],
            strike=float(r[3]),
            option_type=r[4],
            exchange_timestamp=r[5],
            trading_date=t_date,
            open_p=float(r[6]),
            high_p=float(r[7]),
            low_p=float(r[8]),
            close_p=float(r[9]),
            settlement_price=float(r[10]) if r[10] is not None else None,
            volume=int(r[11]),
            open_interest=int(r[12]) if r[12] is not None else None,
            quality_status=r[13],
            tradability_status=r[14],
            data_source=r[15] or "nse_fo_eod_csv",
            config=opt_cfg,
            is_lagged_context=is_lagged,
        )
        by_exp.setdefault(r[2], []).append(c_obj)

    analyzed_snaps = []
    for exp_d in expiries_to_eval:
        c_list = by_exp.get(exp_d, [])
        if not c_list:
            continue
        snap = build_chain_snapshot(
            contracts=c_list,
            underlying=req.underlying,
            trading_date=t_date,
            expiry=exp_d,
            config=opt_cfg,
            operating_mode=req.operating_mode,
            spot_price=spot_price,
            spot_available_at=spot_avail,
            is_lagged_context=is_lagged,
        )
        analyzed_snaps.append(enrich_and_analyze_chain(snap, opt_cfg)["snapshot"])

    resp = select_best_across_snapshots(
        analyzed_snaps,
        requested_option_type=req.requested_option_type,
        decision_timestamp=req.decision_timestamp,
        cfg=sel_cfg,
        account_capital=req.account_capital,
        max_candidates=req.max_candidates,
    )
    OptionsAnalysisRepository(db).persist_selection_run(str(uuid.uuid4()), resp)
    return resp
