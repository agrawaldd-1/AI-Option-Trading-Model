from datetime import datetime
from typing import Any

from app.services.volatility.implied_volatility import compute_iv_percentile_and_rank
from app.services.volatility.iv_rv_comparison import compare_iv_and_rv
from app.services.volatility.schemas import ImpliedVolatilityContext
from app.services.volatility.term_structure import compute_iv_term_structure
from app.services.volatility.configuration import VolatilityConfig


def build_implied_volatility_context(
    *,
    term_structure_rows: list[dict[str, Any]],
    comparable_iv_history: list[float],
    realized_vol: float | None,
    spot_price: float | None,
    iv_available_at: datetime | None,
    is_lagged_eod: bool,
    config: VolatilityConfig,
) -> ImpliedVolatilityContext:
    """Assemble Phase 8.1 IV, term structure, IV percentile/rank, IV/RV comparison, and expected move."""
    if not term_structure_rows:
        return ImpliedVolatilityContext(iv_rv_classification="UNAVAILABLE", is_lagged_eod=is_lagged_eod)

    near_row = term_structure_rows[0]
    atm_iv = near_row.get("atm_iv")
    iv_surf = near_row.get("iv_surface") or {}

    expiry_ivs = [(r["expiry"], r.get("atm_iv")) for r in term_structure_rows if r.get("expiry") is not None]
    near_iv, next_iv, ts_spread = compute_iv_term_structure(expiry_ivs)

    iv_pct, iv_rank = compute_iv_percentile_and_rank(
        comparable_iv_history,
        atm_iv,
        lookback=config.windows.percentile_lookback,
        min_obs=config.windows.min_warmup_observations,
    )
    iv_minus_rv, iv_rv_ratio, iv_rv_cls = compare_iv_and_rv(atm_iv, realized_vol, config.iv_rv)

    em_pts = near_row.get("expected_move_points")
    em_pct = iv_surf.get("expected_move_pct")

    return ImpliedVolatilityContext(
        atm_iv=round(atm_iv, 6) if atm_iv is not None else None,
        atm_call_iv=iv_surf.get("atm_call_iv"),
        atm_put_iv=iv_surf.get("atm_put_iv"),
        call_put_iv_diff=iv_surf.get("call_put_iv_diff"),
        iv_skew=iv_surf.get("iv_skew_otm_put_minus_call"),
        near_term_iv=near_iv,
        next_term_iv=next_iv,
        term_structure_spread=ts_spread,
        iv_percentile=iv_pct,
        iv_rank=iv_rank,
        iv_minus_rv=iv_minus_rv,
        iv_rv_ratio=iv_rv_ratio,
        iv_rv_classification=iv_rv_cls,
        expected_move_points=em_pts,
        expected_move_pct=em_pct,
        reference_spot=spot_price,
        iv_available_at=iv_available_at,
        is_lagged_eod=is_lagged_eod,
        assumptions="HISTORICAL_EOD_ESTIMATE_NOT_INTRADAY_EXECUTABLE" if is_lagged_eod else iv_surf.get("assumptions"),
    )
