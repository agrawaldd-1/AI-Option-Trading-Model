from dataclasses import dataclass, field
from datetime import datetime

from app.models.risk import RiskCapitalAccount


@dataclass
class IsolatedPortfolioState:
    initial_capital: float
    available_cash: float
    reserved_capital: float = 0.0
    unresolved_reserved_capital: float = 0.0
    realized_pnl: float = 0.0
    unrealized_pnl: float = 0.0
    daily_realized_pnl: float = 0.0
    weekly_realized_pnl: float = 0.0
    daily_trades_count: int = 0
    open_positions_count: int = 0
    unresolved_positions_count: int = 0
    total_charges_paid: float = 0.0
    total_slippage_paid: float = 0.0
    max_equity: float = 0.0
    max_drawdown_pct: float = 0.0
    consecutive_losses: int = 0
    max_consecutive_losses: int = 0
    cooldown_until: datetime | None = None
    open_positions: list[dict] = field(default_factory=list)
    equity_curve: list[dict] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.max_equity <= 0:
            self.max_equity = self.initial_capital

    @property
    def total_equity(self) -> float:
        return self.available_cash + self.reserved_capital + self.unrealized_pnl

    def to_risk_capital_account(self, account_uid: str, config_version: str) -> RiskCapitalAccount:
        return RiskCapitalAccount(
            account_uid=account_uid,
            config_version=config_version,
            initial_capital=self.initial_capital,
            available_cash=self.available_cash,
            reserved_capital=self.reserved_capital,
            used_capital=self.reserved_capital,
            realized_pnl=self.realized_pnl,
            unrealized_pnl=self.unrealized_pnl,
            total_equity=self.total_equity,
            max_equity=self.max_equity,
            current_drawdown_pct=self.max_drawdown_pct,
            open_positions_count=self.open_positions_count + self.unresolved_positions_count,
            daily_trades_count=self.daily_trades_count,
            daily_realized_pnl=self.daily_realized_pnl,
            weekly_realized_pnl=self.weekly_realized_pnl,
            consecutive_losses=self.consecutive_losses,
            cooldown_until=self.cooldown_until,
            research_only=True,
            execution_authorized=False,
        )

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

    def mark_to_market(self, entry_price: float, current_bid: float | None, qty: int) -> None:
        if current_bid is not None and current_bid > 0:
            self.unrealized_pnl = round((current_bid - entry_price) * qty, 2)

    def mark_unresolved(self, reserved_inr: float) -> None:
        self.unresolved_reserved_capital += reserved_inr
        self.open_positions_count = max(0, self.open_positions_count - 1)
        self.unresolved_positions_count += 1

    def rollover_session(self, new_date_ist) -> None:
        self.daily_realized_pnl = 0.0
        self.daily_trades_count = 0
        if new_date_ist.weekday() == 0:
            self.weekly_realized_pnl = 0.0

    def close_position_and_settle(self, reserved_inr: float, net_pnl_inr: float, charges_inr: float, slip_inr: float, ts: datetime) -> None:
        rel = min(reserved_inr, self.reserved_capital)
        self.reserved_capital -= rel
        self.available_cash += rel + net_pnl_inr
        self.realized_pnl += net_pnl_inr
        self.daily_realized_pnl += net_pnl_inr
        self.weekly_realized_pnl += net_pnl_inr
        self.total_charges_paid += charges_inr
        self.total_slippage_paid += slip_inr
        self.unrealized_pnl = 0.0
        self.open_positions_count = max(0, self.open_positions_count - 1)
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
