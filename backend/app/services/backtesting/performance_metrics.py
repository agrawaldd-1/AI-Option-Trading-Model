import math
from typing import Any

import numpy as np


def compute_performance_metrics(
    *,
    trades: list[dict[str, Any]],
    initial_capital: float,
    max_drawdown_pct: float,
    max_consecutive_losses: int,
    min_sample_for_ratios: int = 5,
) -> dict[str, Any]:
    """
    Compute backtest performance metrics only when valid closed trades exist.
    Never reports 0% win rate or 0 profit factor when closed_trades == 0; returns None with reason.
    """
    closed = [t for t in trades if t.get("status") == "CLOSED" and t.get("net_pnl_inr") is not None]
    unresolved = [t for t in trades if t.get("status") == "UNRESOLVED_EXIT"]
    n_closed = len(closed)

    if n_closed == 0:
        return {
            "metrics_available": False,
            "undefined_reason": "NO_CLOSED_TRADES_AVAILABLE",
            "closed_trades": 0,
            "unresolved_trades": len(unresolved),
            "gross_pnl_inr": None,
            "net_pnl_inr": None,
            "total_return_pct": None,
            "win_rate": None,
            "loss_rate": None,
            "avg_win_inr": None,
            "avg_loss_inr": None,
            "profit_factor": None,
            "expectancy_inr": None,
            "payoff_ratio": None,
            "max_drawdown_pct": None,
            "recovery_factor": None,
            "sharpe_ratio": None,
            "sortino_ratio": None,
            "calmar_ratio": None,
            "total_charges_inr": None,
            "total_slippage_inr": None,
            "avg_holding_minutes": None,
            "max_consecutive_losses": None,
        }

    net_pnls = np.array([float(t["net_pnl_inr"]) for t in closed], dtype=float)
    gross_pnls = np.array([float(t["gross_pnl_inr"]) for t in closed], dtype=float)
    charges = float(sum(float(t.get("charges_inr", 0.0)) for t in closed))
    slippage = float(sum(float(t.get("slippage_inr", 0.0)) for t in closed))
    holds = [float(t["holding_minutes"]) for t in closed if t.get("holding_minutes") is not None]

    wins = net_pnls[net_pnls > 0]
    losses = net_pnls[net_pnls < 0]
    win_rate = float(len(wins) / n_closed)
    loss_rate = float(len(losses) / n_closed)
    avg_win = float(wins.mean()) if len(wins) > 0 else None
    avg_loss = float(abs(losses.mean())) if len(losses) > 0 else None

    sum_wins = float(wins.sum()) if len(wins) > 0 else 0.0
    sum_losses = float(abs(losses.sum())) if len(losses) > 0 else 0.0
    profit_factor = round(sum_wins / sum_losses, 4) if sum_losses > 0 else None
    payoff_ratio = round(avg_win / avg_loss, 4) if (avg_win is not None and avg_loss is not None and avg_loss > 0) else None

    net_total = float(net_pnls.sum())
    gross_total = float(gross_pnls.sum())
    tot_ret_pct = net_total / max(initial_capital, 1e-9)
    expectancy = float(net_pnls.mean())
    recovery_factor = round(net_total / (max_drawdown_pct * initial_capital), 4) if max_drawdown_pct > 0 else None

    sharpe: float | None = None
    sortino: float | None = None
    calmar: float | None = None
    if n_closed >= min_sample_for_ratios:
        rets = net_pnls / max(initial_capital, 1e-9)
        std = float(np.std(rets, ddof=1))
        if std > 0:
            sharpe = round(float(np.mean(rets) / std * math.sqrt(252.0)), 4)
        downside = rets[rets < 0]
        if len(downside) > 1:
            d_std = float(np.std(downside, ddof=1))
            if d_std > 0:
                sortino = round(float(np.mean(rets) / d_std * math.sqrt(252.0)), 4)
        if max_drawdown_pct > 0:
            calmar = round(tot_ret_pct / max_drawdown_pct, 4)

    return {
        "metrics_available": True,
        "undefined_reason": None if n_closed >= min_sample_for_ratios else "SMALL_SAMPLE_SIZE_RATIOS_OMITTED",
        "annualization_convention": "SQRT_252_TRADING_DAYS",
        "closed_trades": n_closed,
        "unresolved_trades": len(unresolved),
        "gross_pnl_inr": round(gross_total, 2),
        "net_pnl_inr": round(net_total, 2),
        "total_return_pct": round(tot_ret_pct, 6),
        "win_rate": round(win_rate, 4),
        "loss_rate": round(loss_rate, 4),
        "avg_win_inr": round(avg_win, 2) if avg_win is not None else None,
        "avg_loss_inr": round(avg_loss, 2) if avg_loss is not None else None,
        "profit_factor": profit_factor,
        "expectancy_inr": round(expectancy, 2),
        "payoff_ratio": payoff_ratio,
        "max_drawdown_pct": round(max_drawdown_pct, 6),
        "recovery_factor": recovery_factor,
        "sharpe_ratio": sharpe,
        "sortino_ratio": sortino,
        "calmar_ratio": calmar,
        "total_charges_inr": round(charges, 2),
        "total_slippage_inr": round(slippage, 2),
        "avg_holding_minutes": round(float(np.mean(holds)), 2) if holds else None,
        "max_consecutive_losses": max_consecutive_losses,
    }
