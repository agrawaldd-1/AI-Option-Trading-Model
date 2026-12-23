from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.options_analysis import OptionChainSnapshot, OptionQuote
from app.models.strategies import StrategyDecisionLedger


class IntradayOptionQuoteProvider:
    """Provider interface for discovering genuine executable intraday CE/PE option quotes."""

    def count_executable_quotes(self, db: Session) -> int:
        raise NotImplementedError

    def count_sessions_with_quotes(self, db: Session) -> int:
        raise NotImplementedError


class DatabaseIntradayOptionQuoteProvider(IntradayOptionQuoteProvider):
    """PostgreSQL-backed intraday option quote provider (discovers genuine OptionQuote rows)."""

    def count_executable_quotes(self, db: Session) -> int:
        return int(
            db.execute(
                select(func.count(OptionQuote.id)).where(
                    OptionQuote.bid_price.is_not(None),
                    OptionQuote.ask_price.is_not(None),
                    OptionQuote.bid_price > 0,
                    OptionQuote.ask_price >= OptionQuote.bid_price,
                    OptionQuote.exchange_timestamp.is_not(None),
                )
            ).scalar_one()
        )

    def count_sessions_with_quotes(self, db: Session) -> int:
        return int(
            db.execute(
                select(func.count(func.distinct(func.date(OptionQuote.exchange_timestamp)))).where(
                    OptionQuote.bid_price.is_not(None),
                    OptionQuote.ask_price.is_not(None),
                    OptionQuote.bid_price > 0,
                    OptionQuote.ask_price >= OptionQuote.bid_price,
                    OptionQuote.exchange_timestamp.is_not(None),
                )
            ).scalar_one()
        )


def check_historical_execution_data_readiness(
    db: Session,
    provider: IntradayOptionQuoteProvider | None = None,
) -> dict[str, Any]:
    """
    Reconcile genuine data readiness:
      - Counts ONLY target NSE:NIFTY50-INDEX 5m VALID candles.
      - Isolates OptionChainSnapshot analysis_version='1.0.1' and distinguishes snapshots from contract rows.
      - Queries provider for genuine intraday executable OptionQuote rows and session coverage.
    """
    prov = provider or DatabaseIntradayOptionQuoteProvider()
    inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:NIFTY50-INDEX").limit(1)).scalar_one_or_none()
    nifty_5m_count = (
        int(
            db.execute(
                select(func.count(MarketCandle.id)).where(
                    MarketCandle.instrument_id == inst.id,
                    MarketCandle.timeframe == "5m",
                    MarketCandle.quality_status == "VALID",
                )
            ).scalar_one()
        )
        if inst is not None
        else 0
    )
    nifty_sessions = (
        int(
            db.execute(
                select(func.count(func.distinct(func.date(MarketCandle.timestamp)))).where(
                    MarketCandle.instrument_id == inst.id,
                    MarketCandle.timeframe == "5m",
                    MarketCandle.quality_status == "VALID",
                )
            ).scalar_one()
        )
        if inst is not None
        else 0
    )
    strat_count = int(
        db.execute(
            select(func.count(StrategyDecisionLedger.id)).where(
                StrategyDecisionLedger.underlying == "NIFTY",
                StrategyDecisionLedger.research_profile == "SPOT_RESEARCH_BASELINE",
                StrategyDecisionLedger.strategy_version == "1.0.3",
                StrategyDecisionLedger.dataset_version == "pg_strat_41fa91b6913b",
                StrategyDecisionLedger.decision.in_(("BUY_CE", "BUY_PE")),
            )
        ).scalar_one()
    )
    eod_snapshots_v101 = int(
        db.execute(
            select(func.count(OptionChainSnapshot.id)).where(OptionChainSnapshot.configuration_version == "1.0.1")
        ).scalar_one()
    )
    eod_contracts_total = int(
        db.execute(
            select(func.coalesce(func.sum(OptionChainSnapshot.ce_count + OptionChainSnapshot.pe_count), 0)).where(
                OptionChainSnapshot.configuration_version == "1.0.1"
            )
        ).scalar_one()
    )
    intraday_exec_quotes_count = prov.count_executable_quotes(db)
    intraday_sessions = prov.count_sessions_with_quotes(db)
    liquidity_covered_count = int(
        db.execute(
            select(func.count(OptionQuote.id)).where(
                OptionQuote.bid_price.is_not(None),
                OptionQuote.ask_price.is_not(None),
                OptionQuote.bid_price > 0,
                OptionQuote.ask_price >= OptionQuote.bid_price,
                OptionQuote.bid_quantity > 0,
                OptionQuote.ask_quantity > 0,
                OptionQuote.exchange_timestamp.is_not(None),
            )
        ).scalar_one()
    )

    # Count sessions & distinct contracts with causal entry/exit quote availability (>= 2 distinct timestamps) and verified contract metadata
    causal_contract_rows = db.execute(
        select(
            OptionQuote.instrument_id,
            func.date(OptionQuote.exchange_timestamp).label("q_date"),
            func.count(func.distinct(OptionQuote.exchange_timestamp)).label("ts_cnt"),
        )
        .join(Instrument, Instrument.id == OptionQuote.instrument_id)
        .where(
            OptionQuote.bid_price.is_not(None),
            OptionQuote.ask_price.is_not(None),
            OptionQuote.bid_price > 0,
            OptionQuote.ask_price >= OptionQuote.bid_price,
            OptionQuote.bid_quantity > 0,
            OptionQuote.ask_quantity > 0,
            OptionQuote.exchange_timestamp.is_not(None),
            Instrument.expiry_date.is_not(None),
            Instrument.strike_price.is_not(None),
            Instrument.option_type.in_(("CE", "PE")),
            Instrument.lot_size.is_not(None),
            Instrument.lot_size > 0,
        )
        .group_by(OptionQuote.instrument_id, func.date(OptionQuote.exchange_timestamp))
    ).all()
    causal_entry_exit_sessions = len({r.q_date for r in causal_contract_rows if int(r.ts_cnt) >= 2})
    causal_contracts_covered = len({int(r.instrument_id) for r in causal_contract_rows if int(r.ts_cnt) >= 2})
    session_cov = round(intraday_sessions / max(nifty_sessions, 1), 4)

    is_ready = (
        intraday_exec_quotes_count > 0
        and liquidity_covered_count > 0
        and eod_snapshots_v101 > 0
        and causal_entry_exit_sessions > 0
        and session_cov >= 0.80
    )
    status = "READY_FOR_HISTORICAL_BACKTEST" if is_ready else "INSUFFICIENT_EXECUTION_DATA"
    missing: list[str] = []
    if not is_ready:
        if session_cov < 0.80:
            missing.append(
                f"Historical session coverage {session_cov:.4f} ({intraday_sessions}/{nifty_sessions} sessions) below 0.80 threshold"
            )
        if liquidity_covered_count == 0 or causal_entry_exit_sessions == 0:
            missing.append("Genuine historical intraday CE/PE bid/ask quotes with causal entry/exit timestamps and verified lot_size")

    return {
        "historical_backtest_status": status,
        "options_profitability_claimed": False,
        "target_instrument": "NSE:NIFTY50-INDEX",
        "spot_5m_candles_count": nifty_5m_count,
        "spot_sessions_count": nifty_sessions,
        "strategy_directional_signals_count": strat_count,
        "eod_snapshots_v101_count": eod_snapshots_v101,
        "eod_contract_rows_v101_count": eod_contracts_total,
        "intraday_executable_option_quotes_count": intraday_exec_quotes_count,
        "liquidity_covered_quotes_count": liquidity_covered_count,
        "causal_entry_exit_sessions": causal_entry_exit_sessions,
        "causal_contracts_covered": causal_contracts_covered,
        "metadata_provenance_verified": eod_snapshots_v101 > 0,
        "per_session_intraday_execution_coverage": session_cov,
        "missing_requirements": missing,
        "research_only": True,
        "execution_authorized": False,
    }
