from datetime import date, datetime
from typing import Literal

from app.services.options.base import OperatingMode, SelectionStatus
from app.services.options.configuration import ContractSelectionConfig
from app.services.options.contract_eligibility import evaluate_contract_eligibility
from app.services.options.schemas import (
    CandidateEligibilityResult,
    CanonicalOptionChainSnapshot,
    CanonicalOptionContract,
    ContractSelectionResponse,
)


def _score_candidate(
    contract: CanonicalOptionContract,
    res: CandidateEligibilityResult,
    spot_price: float | None,
    trading_date: date,
    cfg: ContractSelectionConfig,
) -> float:
    """
    Documented normalized suitability score in [0, 1].
    Relative research suitability measure only — never a win probability.
    """
    w = cfg.ranking.weights
    target_d = cfg.ranking.target_delta_abs

    delta_score = 1.0 - min(1.0, abs((abs(contract.delta) if contract.delta is not None else target_d) - target_d) / cfg.ranking.delta_tolerance)

    if spot_price and spot_price > 0:
        dist_pct = abs(contract.strike - spot_price) / spot_price
        moneyness_score = max(0.0, 1.0 - min(1.0, dist_pct / cfg.ranking.moneyness_band_pct))
    else:
        moneyness_score = 0.5

    if contract.bid_price is not None and contract.ask_price is not None and contract.ask_price > 0:
        mid = 0.5 * (contract.bid_price + contract.ask_price)
        sp = (contract.ask_price - contract.bid_price) / mid if mid > 0 else 1.0
        spread_score = max(0.0, 1.0 - min(1.0, sp / cfg.eligibility.max_spread_pct))
    else:
        spread_score = 0.0

    vol_score = min(1.0, (contract.volume or 0) / cfg.ranking.volume_scale)
    oi_score = min(1.0, (contract.open_interest or 0) / cfg.ranking.oi_scale)

    iv = contract.implied_volatility if contract.implied_volatility is not None else cfg.ranking.iv_reference
    iv_score = max(0.0, 1.0 - min(1.0, abs(iv - cfg.ranking.iv_reference) / cfg.ranking.iv_tolerance))

    prem = contract.last_traded_price or 1.0
    theta_ratio = abs(contract.theta or 0.0) / max(prem, 1.0)
    theta_score = max(0.0, 1.0 - min(1.0, theta_ratio / cfg.ranking.theta_ratio_scale))

    dte = max(0, (contract.expiry - trading_date).days)
    dte_score = min(1.0, dte / max(1, cfg.eligibility.max_days_to_expiry))

    aff_score = 1.0 if res.affordability_status == "AFFORDABLE" else (0.5 if res.affordability_status == "UNKNOWN" else 0.0)

    score = (
        w.delta_suitability * delta_score
        + w.moneyness * moneyness_score
        + w.spread_quality * spread_score
        + w.volume * vol_score
        + w.open_interest * oi_score
        + w.iv_suitability * iv_score
        + w.theta_exposure * theta_score
        + w.time_to_expiry * dte_score
        + w.affordability * aff_score
    )
    return round(score, 6)


def select_option_contract(
    snapshot: CanonicalOptionChainSnapshot,
    *,
    requested_option_type: Literal["CE", "PE"],
    decision_timestamp: datetime,
    cfg: ContractSelectionConfig,
    account_capital: float | None = None,
    max_candidates: int = 10,
) -> ContractSelectionResponse:
    """
    Screen and rank option contracts from a canonical snapshot.
    Never authorizes live execution in Phase 8 (execution_authorized=False, confidence_probability=None).
    """
    if not snapshot.contracts or snapshot.coverage_status == "UNAVAILABLE":
        return ContractSelectionResponse(
            selection_status="DATA_UNAVAILABLE",
            operating_mode=snapshot.operating_mode,
            underlying=snapshot.underlying,
            requested_option_type=requested_option_type,
            decision_timestamp=decision_timestamp,
            snapshot_available_at=snapshot.available_at,
            selected_contract=None,
            research_candidates=[],
            rejection_reasons=["CHAIN_DATA_UNAVAILABLE"],
            confidence_probability=None,
            configuration_version=cfg.version,
            dataset_version=snapshot.dataset_version,
            execution_authorized=False,
        )

    eligible: list[CandidateEligibilityResult] = []
    rejected_reasons_agg: list[str] = []

    for c in snapshot.contracts:
        if c.option_type != requested_option_type:
            continue
        res = evaluate_contract_eligibility(
            c,
            requested_option_type=requested_option_type,
            operating_mode=snapshot.operating_mode,
            decision_timestamp=decision_timestamp,
            trading_date=snapshot.trading_date,
            cfg=cfg.eligibility,
            account_capital=account_capital,
        )
        if res.eligibility_status in ("RESEARCH_ELIGIBLE", "EXECUTION_ELIGIBLE"):
            res.research_score = _score_candidate(c, res, snapshot.spot_price, snapshot.trading_date, cfg)
            eligible.append(res)
        else:
            for r in res.rejection_reasons:
                if r not in rejected_reasons_agg:
                    rejected_reasons_agg.append(r)

    if not eligible:
        if snapshot.operating_mode == "HISTORICAL_EOD_RESEARCH" and "CONTEMPORANEOUS_INTRADAY_QUOTE_UNAVAILABLE" not in rejected_reasons_agg:
            rejected_reasons_agg.insert(0, "CONTEMPORANEOUS_INTRADAY_QUOTE_UNAVAILABLE")
        return ContractSelectionResponse(
            selection_status="NO_ELIGIBLE_CONTRACT",
            operating_mode=snapshot.operating_mode,
            underlying=snapshot.underlying,
            requested_option_type=requested_option_type,
            decision_timestamp=decision_timestamp,
            snapshot_available_at=snapshot.available_at,
            selected_contract=None,
            research_candidates=[],
            rejection_reasons=rejected_reasons_agg[:20],
            confidence_probability=None,
            configuration_version=cfg.version,
            dataset_version=snapshot.dataset_version,
            execution_authorized=False,
        )

    eligible.sort(key=lambda r: (r.research_score or 0.0, -r.instrument_id), reverse=True)
    top = eligible[:max_candidates]
    sel_status: SelectionStatus = (
        "EXECUTION_ELIGIBLE"
        if top[0].eligibility_status == "EXECUTION_ELIGIBLE"
        else "RESEARCH_CANDIDATES_AVAILABLE"
    )
    top_reasons = (
        ["CONTEMPORANEOUS_INTRADAY_QUOTE_UNAVAILABLE"]
        if snapshot.operating_mode == "HISTORICAL_EOD_RESEARCH"
        else []
    )
    return ContractSelectionResponse(
        selection_status=sel_status,
        operating_mode=snapshot.operating_mode,
        underlying=snapshot.underlying,
        requested_option_type=requested_option_type,
        decision_timestamp=decision_timestamp,
        snapshot_available_at=snapshot.available_at,
        selected_contract=top[0],
        research_candidates=top,
        rejection_reasons=top_reasons,
        confidence_probability=None,
        configuration_version=cfg.version,
        dataset_version=snapshot.dataset_version,
        execution_authorized=False,
    )


def select_best_across_snapshots(
    snapshots: list[CanonicalOptionChainSnapshot],
    *,
    requested_option_type: Literal["CE", "PE"],
    decision_timestamp: datetime,
    cfg: ContractSelectionConfig,
    account_capital: float | None = None,
    max_candidates: int = 10,
) -> ContractSelectionResponse:
    """Evaluate all available eligible expiries rather than forcing only the nearest expiry."""
    if not snapshots:
        return ContractSelectionResponse(
            selection_status="DATA_UNAVAILABLE",
            operating_mode="HISTORICAL_EOD_RESEARCH",
            underlying=cfg.underlying,
            requested_option_type=requested_option_type,
            decision_timestamp=decision_timestamp,
            rejection_reasons=["NO_ELIGIBLE_EXPIRY_SNAPSHOTS"],
            confidence_probability=None,
            configuration_version=cfg.version,
            execution_authorized=False,
        )

    all_eligible: list[CandidateEligibilityResult] = []
    agg_reasons: list[str] = []
    for snap in snapshots:
        resp = select_option_contract(
            snap,
            requested_option_type=requested_option_type,
            decision_timestamp=decision_timestamp,
            cfg=cfg,
            account_capital=account_capital,
            max_candidates=max_candidates,
        )
        all_eligible.extend(resp.research_candidates)
        for r in resp.rejection_reasons:
            if r not in agg_reasons:
                agg_reasons.append(r)

    base_snap = snapshots[0]
    if not all_eligible:
        return ContractSelectionResponse(
            selection_status="NO_ELIGIBLE_CONTRACT",
            operating_mode=base_snap.operating_mode,
            underlying=base_snap.underlying,
            requested_option_type=requested_option_type,
            decision_timestamp=decision_timestamp,
            snapshot_available_at=base_snap.available_at,
            selected_contract=None,
            research_candidates=[],
            rejection_reasons=agg_reasons[:20],
            confidence_probability=None,
            configuration_version=cfg.version,
            dataset_version=base_snap.dataset_version,
            execution_authorized=False,
        )

    all_eligible.sort(key=lambda r: (r.research_score or 0.0, -r.instrument_id), reverse=True)
    top = all_eligible[:max_candidates]
    sel_status: SelectionStatus = (
        "EXECUTION_ELIGIBLE"
        if top[0].eligibility_status == "EXECUTION_ELIGIBLE"
        else "RESEARCH_CANDIDATES_AVAILABLE"
    )
    return ContractSelectionResponse(
        selection_status=sel_status,
        operating_mode=base_snap.operating_mode,
        underlying=base_snap.underlying,
        requested_option_type=requested_option_type,
        decision_timestamp=decision_timestamp,
        snapshot_available_at=base_snap.available_at,
        selected_contract=top[0],
        research_candidates=top,
        rejection_reasons=["CONTEMPORANEOUS_INTRADAY_QUOTE_UNAVAILABLE"]
        if base_snap.operating_mode == "HISTORICAL_EOD_RESEARCH"
        else [],
        confidence_probability=None,
        configuration_version=cfg.version,
        dataset_version=base_snap.dataset_version,
        execution_authorized=False,
    )
