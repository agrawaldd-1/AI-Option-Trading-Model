from typing import Any

from app.services.risk.configuration import RiskConfig


def estimate_adverse_slippage(
    *,
    entry_price: float,
    stop_loss_price: float,
    quantity: int,
    cfg: RiskConfig,
    include_gap_buffer: bool = False,
) -> dict[str, Any]:
    slp = cfg.slippage
    entry_slip = max(entry_price, 0.0) * slp.entry_slippage_pct
    exit_slip = max(stop_loss_price, 0.0) * slp.exit_slippage_pct
    gap_buf = max(entry_price, 0.0) * slp.adverse_gap_buffer_pct if include_gap_buffer else 0.0
    per_unit_slippage = entry_slip + exit_slip + gap_buf
    return {
        "estimated_only": True,
        "entry_slippage_per_unit": round(entry_slip, 4),
        "exit_slippage_per_unit": round(exit_slip, 4),
        "gap_buffer_per_unit": round(gap_buf, 4),
        "total_slippage_per_unit": round(per_unit_slippage, 4),
        "total_estimated_slippage_inr": round(per_unit_slippage * max(quantity, 0), 2),
    }
