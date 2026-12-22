from typing import Any

from app.services.backtesting.configuration import BacktestConfig


def compute_backtest_transaction_costs(
    *,
    entry_price: float,
    exit_price: float,
    quantity: int,
    cfg: BacktestConfig,
) -> dict[str, Any]:
    tc = cfg.costs_and_slippage
    buy_turn = max(entry_price, 0.0) * max(quantity, 0)
    sell_turn = max(exit_price, 0.0) * max(quantity, 0)
    tot_turn = buy_turn + sell_turn
    brokerage = 2.0 * tc.brokerage_per_order_inr if quantity > 0 else 0.0
    stt = sell_turn * tc.stt_sell_pct
    exch = tot_turn * tc.exchange_txn_pct
    sebi = tot_turn * tc.sebi_turnover_pct
    stamp = buy_turn * tc.stamp_duty_buy_pct
    gst = (brokerage + exch + sebi) * tc.gst_on_charges_pct
    total = brokerage + stt + exch + sebi + stamp + gst
    return {
        "brokerage_inr": round(brokerage, 2),
        "stt_inr": round(stt, 2),
        "exchange_txn_inr": round(exch, 2),
        "sebi_inr": round(sebi, 2),
        "stamp_duty_inr": round(stamp, 2),
        "gst_inr": round(gst, 2),
        "total_charges_inr": round(total, 2),
    }
