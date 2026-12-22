import time
import tracemalloc
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.backtesting import (
    BacktestBenchmarkResult,
    BacktestConfigVersion,
    BacktestDataQualityReport,
    BacktestEquityPoint,
    BacktestLifecycleEvent,
    BacktestPerformanceReport,
    BacktestPortfolioSnapshot,
    BacktestPosition,
    BacktestRun,
    BacktestStressResult,
    BacktestTrade,
    BacktestVirtualFill,
    BacktestVirtualOrder,
)
from app.services.backtesting.benchmark import build_benchmark_comparisons
from app.services.backtesting.configuration import BacktestConfig, load_backtesting_config
from app.services.backtesting.data_loader import check_historical_execution_data_readiness
from app.services.backtesting.data_quality import audit_synthetic_bar_quality
from app.services.backtesting.execution_simulator import create_and_fill_virtual_order
from app.services.backtesting.exit_engine import evaluate_virtual_exit
from app.services.backtesting.historical_clock import HistoricalClock
from app.services.backtesting.historical_replay import run_backtest_eligibility_replay
from app.services.backtesting.leakage import audit_run_leakage
from app.services.backtesting.ml_adapter import evaluate_frozen_ml_for_backtest
from app.services.backtesting.performance_metrics import compute_performance_metrics
from app.services.backtesting.portfolio import IsolatedPortfolioState
from app.services.backtesting.point_in_time import HOLDOUT_CUTOFF_DATE_IST
from app.services.backtesting.regime_analysis import compute_all_breakdowns
from app.services.backtesting.risk_adapter import evaluate_risk_for_backtest
from app.services.backtesting.schemas import BacktestRunRequest, SyntheticOptionBar
from app.services.backtesting.stress_testing import run_synthetic_stress_scenarios
from app.services.backtesting.trade_journal import build_trade_journal_record
from app.services.backtesting.transaction_costs import compute_backtest_transaction_costs
from app.services.risk.schemas import OptionContractQuoteInput, RiskEvaluationRequest, SpotContextInput


def _ensure_bt_config_version(db: Session, cfg: BacktestConfig, cfg_hash: str) -> None:
    existing = db.execute(select(BacktestConfigVersion).where(BacktestConfigVersion.version == cfg.version)).scalar_one_or_none()
    if existing is None:
        db.add(
            BacktestConfigVersion(
                version=cfg.version,
                config_hash=cfg_hash,
                config_json=cfg.model_dump(mode="json"),
                simulated_research_only=True,
                execution_authorized=False,
            )
        )
        db.flush()
    elif existing.config_hash != cfg_hash:
        raise ValueError(f"BACKTEST_CONFIG_HASH_MUTATION_FORBIDDEN for version {cfg.version}")


def _execute_bar_stream(
    db: Session,
    *,
    bt_run: BacktestRun,
    bars: list[SyntheticOptionBar],
    cfg: BacktestConfig,
    mode: str,
) -> dict[str, Any]:
    """
    Shared causal execution engine:
      - Maintains pending orders until eligible market events arrive.
      - Never evaluates a candle's earlier OHLC against a position opened at that candle's close.
      - Passes actual isolated per-run portfolio state into the risk engine.
      - Preserves unresolved exposure and capital reservations without silently freeing them.
    """
    clock = HistoricalClock()
    for idx, b in enumerate(bars):
        clock.push(b.available_at, "MARKET_DATA_AVAILABLE", {"idx": idx, "bar": b})

    portfolio = IsolatedPortfolioState(
        initial_capital=cfg.capital.initial_simulated_capital,
        available_cash=cfg.capital.initial_simulated_capital,
    )
    trades_out: list[dict[str, Any]] = []
    leakage_events: list[dict[str, Any]] = []
    strat_signals = 0
    ml_signals = 0
    risk_signals = 0

    open_trade: dict[str, Any] | None = None
    pending_order: dict[str, Any] | None = None

    for ev in clock.iter_sorted():
        db.refresh(bt_run)
        if bt_run.cancellation_requested:
            return {"cancelled": True, "portfolio": portfolio, "trades": trades_out, "leakage_events": leakage_events}

        idx = ev.payload["idx"]
        bar = ev.payload["bar"]
        q_ok, q_reasons = audit_synthetic_bar_quality(bar.open, bar.high, bar.low, bar.close, bar.bid, bar.ask)
        if not q_ok:
            db.add(
                BacktestLifecycleEvent(
                    run_id=bt_run.id,
                    event_type="DATA_QUALITY_REJECTED",
                    event_timestamp=bar.available_at,
                    payload_json={"reasons": q_reasons},
                )
            )
            continue

        # 1. Exit evaluation ONLY on bars strictly AFTER the bar that opened the position, matching contract identity
        if open_trade is not None and idx > open_trade["opened_on_bar_idx"]:
            if bar.contract_symbol != open_trade["contract_symbol"]:
                continue
            portfolio.mark_to_market(open_trade["entry_price"], None if bar.missing_exit_quote else bar.bid, open_trade["quantity"])
            ex_res = evaluate_virtual_exit(
                bar_open=bar.open,
                bar_high=bar.high,
                bar_low=bar.low,
                bar_close=bar.close,
                bar_bid=None if bar.missing_exit_quote else bar.bid,
                bar_timestamp=bar.available_at,
                entry_timestamp=open_trade["entry_timestamp"],
                stop_loss_price=open_trade["stop_loss_price"],
                target_price=open_trade["target_price"],
                cfg=cfg,
                missing_exit_quote=bar.missing_exit_quote,
            )
            if ex_res.get("unresolved"):
                open_trade["status"] = "UNRESOLVED_EXIT"
                open_trade["exit_reason"] = ex_res["exit_reason"]
                portfolio.mark_unresolved(open_trade["reserved_inr"])
                trades_out.append(open_trade)
                open_trade = None
                continue
            if ex_res.get("exit_triggered"):
                ex_px = float(ex_res["exit_price"])
                qty = int(open_trade["quantity"])
                slip_exit = round(ex_px * cfg.costs_and_slippage.exit_slippage_pct * qty, 2)
                adj_exit = max(0.05, ex_px - (ex_px * cfg.costs_and_slippage.exit_slippage_pct))
                tc = compute_backtest_transaction_costs(
                    entry_price=open_trade["entry_price"], exit_price=adj_exit, quantity=qty, cfg=cfg
                )
                gross = round((adj_exit - open_trade["entry_price"]) * qty, 2)
                tot_slip = round(open_trade["slippage_inr"] + slip_exit, 2)
                net = round(gross - tc["total_charges_inr"], 2)
                hold_m = round((bar.available_at - open_trade["entry_timestamp"]).total_seconds() / 60.0, 2)
                open_trade.update(
                    {
                        "exit_timestamp": bar.available_at,
                        "exit_price": round(adj_exit, 4),
                        "gross_pnl_inr": gross,
                        "charges_inr": tc["total_charges_inr"],
                        "slippage_inr": tot_slip,
                        "net_pnl_inr": net,
                        "status": "CLOSED",
                        "exit_reason": ex_res["exit_reason"],
                        "holding_minutes": hold_m,
                    }
                )
                portfolio.close_position_and_settle(open_trade["reserved_inr"], net, tc["total_charges_inr"], tot_slip, bar.available_at)
                trades_out.append(open_trade)
                db.add(
                    BacktestEquityPoint(
                        run_id=bt_run.id,
                        timestamp=bar.available_at,
                        equity=portfolio.total_equity,
                        drawdown_pct=portfolio.max_drawdown_pct,
                    )
                )
                open_trade = None
                continue

        # 2. Fill pending order if eligible on this bar (rechecking capital, identity, expiry, whole-lots)
        if pending_order is not None and open_trade is None:
            ord_uid = pending_order["order_uid"]
            fill_res = create_and_fill_virtual_order(
                order_uid=ord_uid,
                decision_timestamp=pending_order["decision_timestamp"],
                available_at=pending_order["available_at"],
                contract_symbol=pending_order["contract_symbol"],
                quote_contract_symbol=bar.contract_symbol,
                expiry_date=bar.expiry_date,
                side="BUY",
                requested_qty=pending_order["requested_qty"],
                lot_size=pending_order["lot_size"],
                next_quote_timestamp=bar.available_at,
                next_bid=bar.bid,
                next_ask=bar.ask,
                next_volume=bar.volume,
                next_executable_depth=bar.executable_ask_size,
                cfg=cfg,
            )
            req_cap_at_fill = (
                float(fill_res["fill_price"]) * int(fill_res.get("fill_qty", 0))
                if fill_res.get("filled")
                else pending_order["reserved_inr"]
            )
            can_afford = fill_res.get("filled") and (
                req_cap_at_fill <= (portfolio.available_cash + pending_order["reserved_inr"])
            )
            if fill_res.get("filled") and not can_afford:
                fill_res = {"filled": False, "status": "REJECTED", "reason": "INSUFFICIENT_CASH_AT_FILL_REPRICE", "eligible_at": fill_res["eligible_at"]}

            v_ord = BacktestVirtualOrder(
                run_id=bt_run.id,
                order_uid=ord_uid,
                decision_timestamp=pending_order["decision_timestamp"],
                eligible_at=fill_res["eligible_at"],
                contract_symbol=pending_order["contract_symbol"],
                side="BUY",
                order_type="MARKET_SIMULATED",
                requested_qty=pending_order["requested_qty"],
                status=fill_res["status"],
                rejection_reason=fill_res.get("reason"),
            )
            db.add(v_ord)
            db.flush()

            if fill_res.get("filled"):
                portfolio.release_reservation(pending_order["reserved_inr"])
                portfolio.reserve_for_order(req_cap_at_fill)
                portfolio.open_positions_count += 1
                portfolio.daily_trades_count += 1
                leakage_events.append(
                    {
                        "decision_timestamp": pending_order["decision_timestamp"],
                        "available_at": pending_order["available_at"],
                        "quote_timestamp": bar.available_at,
                        "execution_timestamp": fill_res["fill_timestamp"],
                    }
                )
                db.add(
                    BacktestVirtualFill(
                        run_id=bt_run.id,
                        order_id=v_ord.id,
                        fill_timestamp=fill_res["fill_timestamp"],
                        fill_price=fill_res["fill_price"],
                        fill_qty=fill_res["fill_qty"],
                        slippage_inr=fill_res["slippage_inr"],
                        charges_inr=0.0,
                    )
                )
                open_trade = build_trade_journal_record(
                    trade_uid=f"trd_{uuid.uuid4().hex[:12]}",
                    entry_timestamp=fill_res["fill_timestamp"],
                    exit_timestamp=None,
                    strategy_name=pending_order["strategy_name"],
                    source_episode_key=pending_order["source_episode_key"],
                    model_uid=cfg.frozen_ml_model_uid,
                    movement_score=pending_order["movement_score"],
                    risk_evaluation_uid=pending_order["risk_evaluation_uid"],
                    contract_symbol=pending_order["contract_symbol"],
                    strike_price=pending_order["strike_price"],
                    expiry_date=pending_order["expiry_date"],
                    lots=int(fill_res["fill_qty"] // pending_order["lot_size"]),
                    quantity=int(fill_res["fill_qty"]),
                    entry_price=float(fill_res["fill_price"]),
                    stop_loss_price=pending_order["stop_loss_price"],
                    target_price=pending_order["target_price"],
                    exit_price=None,
                    gross_pnl_inr=None,
                    charges_inr=0.0,
                    slippage_inr=float(fill_res["slippage_inr"]),
                    net_pnl_inr=None,
                    status="OPEN",
                    exit_reason=None,
                    holding_minutes=None,
                    mfe_inr=None,
                    mae_inr=None,
                    volatility_regime=pending_order["volatility_regime"],
                    provenance_json={"mode": mode, "synthetic": mode == "SYNTHETIC_EXECUTION_VALIDATION"},
                )
                open_trade["reserved_inr"] = req_cap_at_fill
                open_trade["opened_on_bar_idx"] = idx
            else:
                portfolio.release_reservation(pending_order["reserved_inr"])
            pending_order = None
            continue

        # 3. Signal & risk evaluation -> create pending order (only if no open/pending/unresolved blocking)
        if open_trade is None and pending_order is None and bar.strategy_direction in ("BUY_CE", "BUY_PE"):
            strat_signals += 1
            ml_res = evaluate_frozen_ml_for_backtest(bar.raw_movement_score, cfg)
            if ml_res["decision"] == "ALLOW_RESEARCH_SIGNAL":
                ml_signals += 1
            risk_req = RiskEvaluationRequest(
                mode="HISTORICAL_REPLAY",
                account_uid=f"BT_{bt_run.run_uid}",
                as_of_timestamp=bar.available_at,
                decision_timestamp=bar.timestamp,
                available_at=bar.available_at,
                strategy_name=bar.strategy_name,
                strategy_direction=bar.strategy_direction,
                source_episode_key=bar.source_episode_key,
                ml_decision=ml_res,
                contract=OptionContractQuoteInput(
                    contract_symbol=bar.contract_symbol,
                    option_type=bar.option_type,
                    strike_price=bar.strike_price,
                    expiry_date=bar.expiry_date,
                    ltp=bar.close,
                    bid=bar.bid,
                    ask=bar.ask,
                    volume=bar.volume,
                    open_interest=bar.open_interest,
                    lot_size=bar.lot_size,
                    lot_size_verified=bar.lot_size_verified,
                    quote_timestamp=bar.available_at,
                ),
                spot_context=SpotContextInput(spot_price=bar.spot_price, atr_5m=bar.atr_5m),
            )
            r_res = evaluate_risk_for_backtest(db, risk_req, portfolio=portfolio)
            if r_res["risk_decision"] == "RISK_APPROVED" and r_res.get("proposal"):
                risk_signals += 1
                prop = r_res["proposal"]
                req_cap = float(prop["required_capital_inr"])
                if portfolio.reserve_for_order(req_cap):
                    pending_order = {
                        "order_uid": f"ord_{uuid.uuid4().hex[:12]}",
                        "decision_timestamp": bar.timestamp,
                        "available_at": bar.available_at,
                        "contract_symbol": bar.contract_symbol,
                        "strike_price": bar.strike_price,
                        "expiry_date": bar.expiry_date,
                        "requested_qty": int(prop["quantity"]),
                        "lot_size": int(prop["lot_size"]),
                        "stop_loss_price": float(prop["stop_loss_price"]),
                        "target_price": float(prop["target_price"]),
                        "reserved_inr": req_cap,
                        "strategy_name": bar.strategy_name,
                        "source_episode_key": bar.source_episode_key,
                        "movement_score": bar.raw_movement_score,
                        "risk_evaluation_uid": r_res["evaluation_uid"],
                        "volatility_regime": bar.volatility_regime,
                    }

    if open_trade is not None:
        open_trade["status"] = "UNRESOLVED_EXIT"
        open_trade["exit_reason"] = "END_OF_STREAM_UNRESOLVED"
        portfolio.mark_unresolved(open_trade["reserved_inr"])
        trades_out.append(open_trade)

    return {
        "cancelled": False,
        "portfolio": portfolio,
        "trades": trades_out,
        "leakage_events": leakage_events,
        "strat_signals": strat_signals,
        "ml_signals": ml_signals,
        "risk_signals": risk_signals,
    }


def run_backtest(db: Session, req: BacktestRunRequest) -> dict[str, Any]:
    cfg, cfg_hash = load_backtesting_config()
    _ensure_bt_config_version(db, cfg, cfg_hash)

    if req.end_date_ist is not None and req.end_date_ist > HOLDOUT_CUTOFF_DATE_IST:
        raise ValueError(f"Requested end_date_ist {req.end_date_ist} exceeds holdout cutoff {HOLDOUT_CUTOFF_DATE_IST}")

    run_uid = f"bt_{uuid.uuid4().hex[:14]}"
    manifest = {
        "run_uid": run_uid,
        "mode": req.mode,
        "config_version": cfg.version,
        "config_hash": cfg_hash,
        "start_date_ist": req.start_date_ist.isoformat() if req.start_date_ist else None,
        "end_date_ist": req.end_date_ist.isoformat() if req.end_date_ist else None,
        "strategy_version": cfg.strategy_version,
        "frozen_ml_policy_version": cfg.frozen_ml_policy_version,
        "frozen_ml_model_uid": cfg.frozen_ml_model_uid,
        "risk_config_version": cfg.risk_config_version,
        "research_only": True,
        "execution_authorized": False,
        "options_profitability_claimed": False,
    }
    bt_run = BacktestRun(
        run_uid=run_uid,
        mode=req.mode,
        status="RUNNING",
        config_version=cfg.version,
        config_hash=cfg_hash,
        manifest_json=manifest,
        execution_authorized=False,
        started_at=datetime.now(timezone.utc),
    )
    db.add(bt_run)
    db.commit()
    db.refresh(bt_run)

    try:
        if req.mode == "HISTORICAL_OPTIONS_BACKTEST":
            readiness = check_historical_execution_data_readiness(db)
            if readiness["intraday_executable_option_quotes_count"] == 0:
                perf = compute_performance_metrics(
                    trades=[],
                    initial_capital=cfg.capital.initial_simulated_capital,
                    max_drawdown_pct=0.0,
                    max_consecutive_losses=0,
                )
                db.add(BacktestDataQualityReport(run_id=bt_run.id, readiness_status=readiness["historical_backtest_status"], report_json=readiness))
                db.add(BacktestPerformanceReport(run_id=bt_run.id, metrics_json=perf, breakdown_json={}))
                bt_run.status = "INSUFFICIENT_EXECUTION_DATA"
                bt_run.completed_at = datetime.now(timezone.utc)
                db.commit()
                return {
                    "run_uid": run_uid,
                    "status": bt_run.status,
                    "readiness": readiness,
                    "performance": perf,
                    "research_only": True,
                    "execution_authorized": False,
                }
            raise ValueError("HISTORICAL_OPTIONS_BACKTEST must use database OptionQuote stream, never synthetic_bars.")

        if req.mode == "HISTORICAL_DATA_ELIGIBILITY":
            elig = run_backtest_eligibility_replay(
                db,
                cfg=cfg,
                bt_run=bt_run,
                start_date_ist=req.start_date_ist,
                end_date_ist=req.end_date_ist,
                batch_size=req.batch_size,
                max_rows=req.max_rows,
            )
            perf = compute_performance_metrics(
                trades=[],
                initial_capital=cfg.capital.initial_simulated_capital,
                max_drawdown_pct=0.0,
                max_consecutive_losses=0,
            )
            db.add(BacktestDataQualityReport(run_id=bt_run.id, readiness_status=elig["historical_backtest_status"], report_json=elig))
            db.add(BacktestPerformanceReport(run_id=bt_run.id, metrics_json=perf, breakdown_json={}))
            db.refresh(bt_run)
            if elig.get("cancelled") or bt_run.cancellation_requested:
                bt_run.status = "CANCELLED"
            else:
                bt_run.status = "COMPLETED"
            bt_run.duration_sec = elig["duration_sec"]
            bt_run.peak_memory_mb = elig["peak_memory_mb"]
            bt_run.completed_at = datetime.now(timezone.utc)
            db.commit()
            return {"run_uid": run_uid, "status": bt_run.status, "eligibility": elig, "performance": perf, "research_only": True, "execution_authorized": False}

        # SYNTHETIC_EXECUTION_VALIDATION (shared causal execution engine)
        t0 = time.perf_counter()
        tracemalloc.start()
        bars = req.synthetic_bars or []
        if len(bars) < 2:
            raise ValueError("SYNTHETIC_EXECUTION_VALIDATION requires at least 2 chronological synthetic bars")

        exec_res = _execute_bar_stream(db, bt_run=bt_run, bars=bars, cfg=cfg, mode=req.mode)
        if exec_res["cancelled"]:
            if tracemalloc.is_tracing():
                tracemalloc.stop()
            bt_run.status = "CANCELLED"
            bt_run.completed_at = datetime.now(timezone.utc)
            db.commit()
            return {"run_uid": run_uid, "status": "CANCELLED", "research_only": True, "execution_authorized": False}

        portfolio: IsolatedPortfolioState = exec_res["portfolio"]
        trades_out: list[dict[str, Any]] = exec_res["trades"]
        leakage_events: list[dict[str, Any]] = exec_res["leakage_events"]

        for t in trades_out:
            t_clean = {k: v for k, v in t.items() if k not in ("reserved_inr", "opened_on_bar_idx")}
            db.add(BacktestTrade(run_id=bt_run.id, **t_clean))
            db.add(
                BacktestPosition(
                    run_id=bt_run.id,
                    contract_symbol=t["contract_symbol"],
                    option_type="CE",
                    quantity=t["quantity"],
                    entry_price=t["entry_price"],
                    stop_loss_price=t["stop_loss_price"],
                    target_price=t["target_price"],
                    status=t["status"],
                    opened_at=t["entry_timestamp"],
                    closed_at=t["exit_timestamp"],
                )
            )

        perf = compute_performance_metrics(
            trades=trades_out,
            initial_capital=cfg.capital.initial_simulated_capital,
            max_drawdown_pct=portfolio.max_drawdown_pct,
            max_consecutive_losses=portfolio.max_consecutive_losses,
            equity_curve=portfolio.equity_curve,
            unresolved_exposure_inr=portfolio.unresolved_reserved_capital,
        )
        breakdowns = compute_all_breakdowns(trades_out)
        leak_report = audit_run_leakage(leakage_events)
        db.add(BacktestPerformanceReport(run_id=bt_run.id, metrics_json=perf, breakdown_json=breakdowns))
        db.add(BacktestDataQualityReport(run_id=bt_run.id, readiness_status="SYNTHETIC_VALIDATION_ONLY", report_json=leak_report))
        db.add(
            BacktestPortfolioSnapshot(
                run_id=bt_run.id,
                as_of_timestamp=datetime.now(timezone.utc),
                available_cash=portfolio.available_cash,
                reserved_capital=portfolio.reserved_capital,
                realized_pnl=portfolio.realized_pnl,
                unrealized_pnl=portfolio.unrealized_pnl,
                total_equity=portfolio.total_equity,
                drawdown_pct=portfolio.max_drawdown_pct,
            )
        )

        if req.run_benchmarks:
            for b_row in build_benchmark_comparisons(
                strategy_only_signals=exec_res["strat_signals"],
                ml_passed_signals=exec_res["ml_signals"],
                risk_approved_signals=exec_res["risk_signals"],
                net_pnl_inr=perf.get("net_pnl_inr"),
            ):
                db.add(BacktestBenchmarkResult(run_id=bt_run.id, comparator_name=b_row["comparator_name"], metrics_json=b_row))

        if req.run_stress_tests:
            for s_row in run_synthetic_stress_scenarios(
                base_net_pnl_inr=perf.get("net_pnl_inr"),
                base_charges_inr=float(perf.get("total_charges_inr") or 0.0),
                base_slippage_inr=float(perf.get("total_slippage_inr") or 0.0),
            ):
                db.add(BacktestStressResult(run_id=bt_run.id, scenario_name=s_row["scenario_name"], result_json=s_row))

        _, peak_mem = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        bt_run.status = "COMPLETED"
        bt_run.duration_sec = round(time.perf_counter() - t0, 3)
        bt_run.peak_memory_mb = round(peak_mem / (1024 * 1024), 2)
        bt_run.completed_at = datetime.now(timezone.utc)
        db.commit()
        return {
            "run_uid": run_uid,
            "status": "COMPLETED",
            "mode": req.mode,
            "performance": perf,
            "breakdowns": breakdowns,
            "leakage": leak_report,
            "equity_curve": portfolio.equity_curve,
            "research_only": True,
            "execution_authorized": False,
        }
    except Exception as exc:
        if tracemalloc.is_tracing():
            tracemalloc.stop()
        db.rollback()
        bt_run.status = "FAILED"
        bt_run.error_details = f"{type(exc).__name__}: {exc}"
        bt_run.completed_at = datetime.now(timezone.utc)
        db.commit()
        raise
