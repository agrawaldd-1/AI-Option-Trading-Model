from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class IsolatedPortfolioState:
    initial_capital: float
    available_cash: float
    reserved_capital: float = 0.0
    realized_pnl: float = 0.0
    unrealized_pnl: float = 0.0
    max_equity: float = 0.0
    max_drawdown_pct: float = 0.0
    consecutive_losses: int = 0
    max_consecutive_losses: int = 0
    open_positions: list[dict] = field(default_factory=list)
    equity_curve: list[dict] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.max_equity <= 0:
            self.max_equity = self.initial_capital

    @property
    def total_equity(self) -> float:
        return self.available_cash + self.reserved_capital + self.unrealized_pnl

    def reserve_for_order(self, amount_inr: float) -> bool:
        if amount_inr > self.available_cash or amount_inr <= 0:
            return False
        self.available_cash -= amount_inr
        self.reserved_capital += amount_inr
        return True

    def release_reservation(self, amount_inr: float) -> None:
        rel = min(amount_inr, self.reserved_capital)
        self.reserved_capital -= rel
        self.available_cash += rel

    def close_position_and_settle(self, reserved_inr: float, net_pnl_inr: float, ts: datetime) -> None:
        rel = min(reserved_inr, self.reserved_capital)
        self.reserved_capital -= rel
        self.available_cash += rel + net_pnl_inr
        self.realized_pnl += net_pnl_inr
        self.unrealized_pnl = 0.0
        if net_pnl_inr < 0:
            self.consecutive_losses += 1
            self.max_consecutive_losses = max(self.max_consecutive_losses, self.consecutive_losses)
        elif net_pnl_inr > 0:
            self.consecutive_losses = 0
        eq = self.total_equity
        self.max_equity = max(self.max_equity, eq)
        dd = (self.max_equity - eq) / max(self.max_equity, 1e-9)
        self.max_drawdown_pct = max(self.max_drawdown_pct, dd)
        self.equity_curve.append({"timestamp": ts.isoformat(), "equity": round(eq, 2), "drawdown_pct": round(dd, 6)})
