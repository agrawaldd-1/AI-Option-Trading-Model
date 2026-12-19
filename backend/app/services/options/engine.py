from typing import Any

from app.services.options.concentration import compute_oi_concentration
from app.services.options.configuration import OptionsAnalysisConfig
from app.services.options.expected_move import compute_iv_surface_and_expected_move
from app.services.options.expiry_calendar import compute_expiry_timestamp_utc
from app.services.options.greeks import compute_bsm_greeks
from app.services.options.implied_volatility import solve_implied_volatility_bsm
from app.services.options.max_pain import compute_max_pain
from app.services.options.moneyness import compute_moneyness
from app.services.options.oi_analysis import compute_oi_metrics
from app.services.options.pcr import compute_pcr_metrics
from app.services.options.schemas import CanonicalOptionChainSnapshot, CanonicalOptionContract


def enrich_and_analyze_chain(
    snapshot: CanonicalOptionChainSnapshot,
    config: OptionsAnalysisConfig,
    prev_snapshot: CanonicalOptionChainSnapshot | None = None,
    prev_pcr_oi: float | None = None,
) -> dict[str, Any]:
    """
    Enrich canonical contracts with conditional BSM IV, Greeks, and moneyness (only when spot & T > 0 are valid),
    and compute expiry-level OI, concentration, PCR, Max Pain, and expected move.
    """
    pricing_cfg = config.pricing
    if pricing_cfg.model != "BLACK_SCHOLES_MERTON":
        raise ValueError(f"Unsupported pricing model configuration: {pricing_cfg.model}")
    expiry_utc = compute_expiry_timestamp_utc(
        snapshot.expiry,
        pricing_cfg.expiry_close_ist_hour,
        pricing_cfg.expiry_close_ist_minute,
    )
    seconds_to_exp = (expiry_utc - snapshot.exchange_timestamp).total_seconds()
    t_years = seconds_to_exp / (pricing_cfg.day_count_basis * 86400.0)
    has_valid_t = t_years >= pricing_cfg.min_time_to_expiry_years
    spot = snapshot.spot_price

    enriched_contracts: list[CanonicalOptionContract] = []
    contract_metrics_rows: list[dict[str, Any]] = []

    for c in snapshot.contracts:
        mny = compute_moneyness(
            spot=spot,
            strike=c.strike,
            option_type=c.option_type,
            atm_region_pct=config.oi_analysis.atm_region_pct,
        )
        # Use traded premium (never zero-volume settlement) for EOD IV if spot & T are valid
        prem_for_iv = c.last_traded_price
        iv_val: float | None = None
        iv_status = "MISSING_INPUTS"
        if spot is not None and has_valid_t and prem_for_iv is not None and prem_for_iv > 0:
            iv_res = solve_implied_volatility_bsm(
                market_price=prem_for_iv,
                spot=spot,
                strike=c.strike,
                t=t_years,
                r=pricing_cfg.risk_free_rate_annual,
                q=pricing_cfg.dividend_yield_annual,
                option_type=c.option_type,
                min_vol=pricing_cfg.iv_min_vol,
                max_vol=pricing_cfg.iv_max_vol,
                tol=pricing_cfg.iv_tolerance,
                max_iter=pricing_cfg.iv_max_iterations,
            )
            iv_val = iv_res.implied_volatility
            iv_status = iv_res.status

        greeks = compute_bsm_greeks(
            spot=spot,
            strike=c.strike,
            t=t_years if has_valid_t else None,
            r=pricing_cfg.risk_free_rate_annual,
            q=pricing_cfg.dividend_yield_annual,
            sigma=iv_val,
            option_type=c.option_type,
            day_count_basis=pricing_cfg.day_count_basis,
            iv_source="CALCULATED_FROM_EOD" if iv_val is not None else "UNAVAILABLE",
        )

        updated = c.model_copy(
            update={
                "implied_volatility": iv_val,
                "delta": greeks.delta,
                "gamma": greeks.gamma,
                "theta": greeks.theta_per_day,
                "vega": greeks.vega_per_pct_vol,
                "pricing_model": greeks.pricing_model,
                "derived_field_availability": {
                    **c.derived_field_availability,
                    "iv": iv_val is not None,
                    "greeks": greeks.status == "AVAILABLE",
                    "moneyness": mny.region != "UNAVAILABLE",
                },
                "estimation_assumptions": {
                    **c.estimation_assumptions,
                    "iv_status": iv_status,
                    "risk_free_rate": pricing_cfg.risk_free_rate_annual,
                    "dividend_yield": pricing_cfg.dividend_yield_annual,
                    "theta_unit": "per_day",
                    "vega_unit": "per_1pct_vol",
                },
            }
        )
        enriched_contracts.append(updated)
        contract_metrics_rows.append(
            {
                "instrument_id": c.instrument_id,
                "strike": c.strike,
                "option_type": c.option_type,
                "moneyness_region": mny.region,
                "strike_distance_points": mny.strike_distance_points,
                "strike_distance_pct": mny.strike_distance_pct,
                "log_moneyness": mny.log_moneyness,
                "implied_volatility": iv_val,
                "iv_status": iv_status,
                "delta": greeks.delta,
                "gamma": greeks.gamma,
                "theta_per_day": greeks.theta_per_day,
                "vega_per_pct": greeks.vega_per_pct_vol,
                "rho": greeks.rho_per_unit_rate,
            }
        )

    enriched_snap = snapshot.model_copy(update={"contracts": enriched_contracts})
    prev_map = {c.instrument_id: c for c in prev_snapshot.contracts} if prev_snapshot else None
    oi_summary, per_contract_oi = compute_oi_metrics(enriched_contracts, prev_map, config.oi_analysis)
    concentration = compute_oi_concentration(enriched_contracts, per_contract_oi, spot, config.oi_analysis)

    prev_comparable = True
    if prev_snapshot is not None:
        curr_strikes = {round(c.strike, 4) for c in enriched_contracts}
        prev_strikes = {round(c.strike, 4) for c in prev_snapshot.contracts}
        union_cnt = len(curr_strikes | prev_strikes)
        overlap_ratio = (len(curr_strikes & prev_strikes) / union_cnt) if union_cnt > 0 else 0.0
        prev_comparable = overlap_ratio >= config.pcr.min_coverage_ratio_for_comparison

    pcr = compute_pcr_metrics(
        enriched_contracts,
        spot,
        config.pcr,
        prev_pcr_oi=prev_pcr_oi,
        prev_coverage_comparable=prev_comparable,
    )
    max_pain = compute_max_pain(enriched_contracts, enriched_snap.coverage_status, spot)
    iv_surface = compute_iv_surface_and_expected_move(
        enriched_contracts,
        spot,
        t_years if has_valid_t else None,
        atm_max_distance_pct=pricing_cfg.atm_max_distance_pct,
    )

    return {
        "snapshot": enriched_snap,
        "oi_summary": oi_summary,
        "per_contract_oi": per_contract_oi,
        "concentration": concentration,
        "pcr": pcr,
        "max_pain": max_pain,
        "iv_surface": iv_surface,
        "contract_metrics": contract_metrics_rows,
    }
