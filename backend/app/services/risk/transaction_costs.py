from typing import Any

from app.services.risk.configuration import RiskConfig


def estimate_round_trip_transaction_costs(
    *,
    entry_price: float,
    exit_price: float,
    quantity: int,
    cfg: RiskConfig,
) -> dict[str, Any]:
    """
    Estimate research transaction costs (brokerage, STT, exchange txn, GST, SEBI, stamp duty).
    Explicitly marked as estimated research costs, not actual historical/live broker billing.
    """
    tc = cfg.transaction_costs
    buy_turnover = max(entry_price, 0.0) * max(quantity, 0)
    sell_turnover = max(exit_price, 0.0) * max(quantity, 0)
    total_turnover = buy_turnover + sell_turnover

    brokerage = 2.0 * tc.brokerage_per_order_inr if quantity > 0 else 0.0
    stt = sell_turnover * tc.stt_sell_pct
    exchange_txn = total_turnover * tc.exchange_txn_pct
    sebi = total_turnover * tc.sebi_turnover_pct
    stamp_duty = buy_turnover * tc.stamp_duty_buy_pct
    gst = (brokerage + exchange_txn + sebi) * tc.gst_on_charges_pct
    total = brokerage + stt + exchange_txn + sebi + stamp_duty + gst

    return {
        "schedule_label": tc.schedule_label,
        "estimated_only": True,
        "brokerage_inr": round(brokerage, 2),
        "stt_inr": round(stt, 2),
        "exchange_txn_inr": round(exchange_txn, 2),
        "sebi_inr": round(sebi, 2),
        "stamp_duty_inr": round(stamp_duty, 2),
        "gst_inr": round(gst, 2),
        "total_estimated_charges_inr": round(total, 2),
    }
