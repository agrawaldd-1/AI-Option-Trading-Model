from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.risk import (
    RiskCapitalAccount,
    RiskCapitalSnapshot,
    RiskConfigVersion,
    RiskKillSwitchState,
)
from app.services.risk.configuration import RiskConfig


def ensure_risk_config_and_account(
    db: Session,
    cfg: RiskConfig,
    cfg_hash: str,
    account_uid: str = "SIM_RESEARCH_DEFAULT",
) -> RiskCapitalAccount:
    """Ensure versioned risk config and simulated research account exist transaction-safely."""
    existing_cfg = db.execute(
        select(RiskConfigVersion).where(RiskConfigVersion.version == cfg.version)
    ).scalar_one_or_none()
    if existing_cfg is None:
        db.add(
            RiskConfigVersion(
                version=cfg.version,
                config_hash=cfg_hash,
                config_json=cfg.model_dump(),
                simulated_research_only=True,
                live_trading_enabled=False,
                execution_authorized=False,
            )
        )
        db.flush()

    acct = db.execute(
        select(RiskCapitalAccount).where(RiskCapitalAccount.account_uid == account_uid)
    ).scalar_one_or_none()
    if acct is None:
        init_cap = float(cfg.capital.initial_simulated_capital)
        acct = RiskCapitalAccount(
            account_uid=account_uid,
            config_version=cfg.version,
            initial_capital=init_cap,
            available_cash=init_cap,
            reserved_capital=0.0,
            used_capital=0.0,
            realized_pnl=0.0,
            unrealized_pnl=0.0,
            total_equity=init_cap,
            max_equity=init_cap,
            current_drawdown_pct=0.0,
            open_positions_count=0,
            daily_trades_count=0,
            daily_realized_pnl=0.0,
            weekly_realized_pnl=0.0,
            consecutive_losses=0,
            research_only=True,
            execution_authorized=False,
        )
        db.add(acct)
        db.flush()
        db.add(
            RiskKillSwitchState(
                account_uid=account_uid,
                state="ACTIVE",
                reason="Initialized simulated research account",
                updated_by="SYSTEM",
            )
        )
        db.commit()
        db.refresh(acct)
    return acct


def compute_account_risk_budget(acct: RiskCapitalAccount, cfg: RiskConfig) -> dict[str, Any]:
    """Compute available risk budget and capital limits without ever exceeding available_cash."""
    equity = max(float(acct.total_equity), 0.0)
    avail_cash = max(float(acct.available_cash), 0.0)
    per_trade_budget = min(equity * cfg.capital.risk_per_trade_pct, avail_cash)
    max_daily_loss_inr = equity * cfg.capital.max_daily_loss_pct
    remaining_daily_loss_budget = max(0.0, max_daily_loss_inr + float(acct.daily_realized_pnl))
    effective_risk_budget = min(per_trade_budget, remaining_daily_loss_budget, avail_cash)
    max_cap_exp_inr = equity * cfg.capital.max_capital_exposure_pct
    remaining_cap_exp_inr = max(0.0, min(avail_cash, max_cap_exp_inr - float(acct.used_capital) - float(acct.reserved_capital)))
    max_prem_exp_inr = equity * cfg.capital.max_premium_exposure_pct
    remaining_prem_exp_inr = max(0.0, min(remaining_cap_exp_inr, max_prem_exp_inr - float(acct.used_capital)))
    return {
        "total_equity": round(equity, 2),
        "available_cash": round(avail_cash, 2),
        "used_capital": round(float(acct.used_capital), 2),
        "reserved_capital": round(float(acct.reserved_capital), 2),
        "per_trade_risk_budget_inr": round(per_trade_budget, 2),
        "effective_risk_budget_inr": round(effective_risk_budget, 2),
        "remaining_daily_loss_budget_inr": round(remaining_daily_loss_budget, 2),
        "remaining_capital_exposure_inr": round(remaining_cap_exp_inr, 2),
        "remaining_premium_exposure_inr": round(remaining_prem_exp_inr, 2),
    }


def record_capital_snapshot(db: Session, acct: RiskCapitalAccount, as_of_ts: datetime) -> None:
    db.add(
        RiskCapitalSnapshot(
            account_id=acct.id,
            as_of_timestamp=as_of_ts,
            total_equity=float(acct.total_equity),
            available_cash=float(acct.available_cash),
            used_capital=float(acct.used_capital),
            current_drawdown_pct=float(acct.current_drawdown_pct),
            daily_realized_pnl=float(acct.daily_realized_pnl),
            open_exposure_inr=float(acct.used_capital),
        )
    )
