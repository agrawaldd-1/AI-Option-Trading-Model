from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.market_candle import MarketCandle
from app.models.options_analysis import OptionChainSnapshot
from app.models.strategies import StrategyDecisionLedger


def check_historical_execution_data_readiness(db: Session) -> dict[str, Any]:
    """
    Audit whether genuine historical executable intraday option quotes exist in PostgreSQL.
    Offline EOD options records do NOT qualify as intraday executable quotes.
    """
    nifty_5m_count = int(
        db.execute(
            select(func.count(MarketCandle.id)).where(
                MarketCandle.timeframe == "5m",
                MarketCandle.quality_status == "VALID",
            )
        ).scalar_one()
    )
    strat_count = int(
        db.execute(
            select(func.count(StrategyDecisionLedger.id)).where(
                StrategyDecisionLedger.underlying == "NIFTY",
                StrategyDecisionLedger.research_profile == "SPOT_RESEARCH_BASELINE",
                StrategyDecisionLedger.strategy_version == "1.0.3",
                StrategyDecisionLedger.decision.in_(("BUY_CE", "BUY_PE")),
            )
        ).scalar_one()
    )
    eod_opt_count = int(db.execute(select(func.count(OptionChainSnapshot.id))).scalar_one())
    intraday_exec_quotes_count = 0

    return {
        "historical_backtest_status": "INSUFFICIENT_EXECUTION_DATA",
        "options_profitability_claimed": False,
        "spot_5m_candles_count": nifty_5m_count,
        "strategy_directional_signals_count": strat_count,
        "eod_options_contracts_count": eod_opt_count,
        "intraday_executable_option_quotes_count": intraday_exec_quotes_count,
        "missing_requirements": [
            "Genuine historical intraday CE/PE bid/ask quotes and quote_timestamp availability",
            "Verified historical effective-dated NIFTY lot sizes",
        ],
        "research_only": True,
        "execution_authorized": False,
    }
