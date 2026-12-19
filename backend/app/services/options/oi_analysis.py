from dataclasses import dataclass

from app.services.options.base import BuildupClassification
from app.services.options.configuration import OiAnalysisConfig
from app.services.options.schemas import CanonicalOptionContract


@dataclass(frozen=True)
class ContractOiMetrics:
    instrument_id: int
    strike: float
    option_type: str
    open_interest: int | None
    previous_oi: int | None
    abs_oi_change: int | None
    pct_oi_change: float | None
    price_change_pct: float | None
    buildup: BuildupClassification
    measurement_horizon: str


def classify_buildup(
    *,
    abs_oi_change: int | None,
    pct_oi_change: float | None,
    price_change_pct: float | None,
    volume: int | None,
    tradability_status: str,
    cfg: OiAnalysisConfig,
) -> BuildupClassification:
    """
    Heuristic OI + price buildup classification.
    Never uses zero-volume settlement records as actively traded price moves.
    """
    if volume is None or volume <= 0 or tradability_status == "NO_TRADES":
        return "UNKNOWN"
    if abs_oi_change is None or pct_oi_change is None or price_change_pct is None:
        return "UNKNOWN"

    oi_material = (
        abs(abs_oi_change) >= cfg.materiality_min_abs_oi_change
        and abs(pct_oi_change) >= cfg.materiality_oi_change_pct
    )
    price_material = abs(price_change_pct) >= cfg.materiality_price_change_pct

    if not oi_material and not price_material:
        return "NO_MATERIAL_CHANGE"
    if not oi_material or not price_material:
        return "MIXED"

    if price_change_pct > 0 and abs_oi_change > 0:
        return "LONG_BUILDUP_CANDIDATE"
    if price_change_pct < 0 and abs_oi_change > 0:
        return "SHORT_BUILDUP_CANDIDATE"
    if price_change_pct > 0 and abs_oi_change < 0:
        return "SHORT_COVERING_CANDIDATE"
    if price_change_pct < 0 and abs_oi_change < 0:
        return "LONG_UNWINDING_CANDIDATE"
    return "MIXED"


def compute_oi_metrics(
    contracts: list[CanonicalOptionContract],
    prev_contracts_by_id: dict[int, CanonicalOptionContract] | None,
    cfg: OiAnalysisConfig,
    horizon: str = "1d",
) -> tuple[dict[str, int | None], list[ContractOiMetrics]]:
    """
    Compute expiry-level call/put OI totals and per-contract OI changes using identical instrument_id.
    Never treats missing previous observation as previous OI of zero.
    """
    prev_map = prev_contracts_by_id or {}
    total_call_oi = sum(c.open_interest for c in contracts if c.option_type == "CE" and c.open_interest is not None)
    total_put_oi = sum(c.open_interest for c in contracts if c.option_type == "PE" and c.open_interest is not None)
    has_ce_oi = any(c.option_type == "CE" and c.open_interest is not None for c in contracts)
    has_pe_oi = any(c.option_type == "PE" and c.open_interest is not None for c in contracts)

    per_contract: list[ContractOiMetrics] = []
    for c in contracts:
        prev = prev_map.get(c.instrument_id)
        prev_oi = prev.open_interest if prev is not None else None
        abs_chg: int | None = None
        pct_chg: float | None = None
        if c.open_interest is not None and prev_oi is not None:
            abs_chg = c.open_interest - prev_oi
            if prev_oi > 0:
                pct_chg = abs_chg / prev_oi

        price_chg_pct: float | None = None
        if (
            prev is not None
            and c.last_traded_price is not None
            and prev.last_traded_price is not None
            and prev.last_traded_price > 0
        ):
            price_chg_pct = (c.last_traded_price - prev.last_traded_price) / prev.last_traded_price

        buildup = classify_buildup(
            abs_oi_change=abs_chg,
            pct_oi_change=pct_chg,
            price_change_pct=price_chg_pct,
            volume=c.volume,
            tradability_status=c.tradability_status,
            cfg=cfg,
        )
        per_contract.append(
            ContractOiMetrics(
                instrument_id=c.instrument_id,
                strike=c.strike,
                option_type=c.option_type,
                open_interest=c.open_interest,
                previous_oi=prev_oi,
                abs_oi_change=abs_chg,
                pct_oi_change=round(pct_chg, 6) if pct_chg is not None else None,
                price_change_pct=round(price_chg_pct, 6) if price_chg_pct is not None else None,
                buildup=buildup,
                measurement_horizon=horizon,
            )
        )

    summary = {
        "total_call_oi": total_call_oi if has_ce_oi else None,
        "total_put_oi": total_put_oi if has_pe_oi else None,
    }
    return summary, per_contract
