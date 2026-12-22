from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from app.market_data.services.trading_calendar import is_nse_trading_day

IST = ZoneInfo("Asia/Kolkata")


class LiveCandleAggregator:
    """Maintains separate forming and completed 5m candle states using NSE session alignment."""

    def __init__(self) -> None:
        self.forming: dict[str, dict[str, Any]] = {}
        self.completed: list[dict[str, Any]] = []

    def add_tick(self, symbol: str, exchange_ts: datetime, price: float, volume: int = 0) -> dict[str, Any] | None:
        ex = exchange_ts if exchange_ts.tzinfo else exchange_ts.replace(tzinfo=timezone.utc)
        ist_dt = ex.astimezone(IST)
        if not is_nse_trading_day(ist_dt.date()):
            return None
        bucket_min = (ist_dt.minute // 5) * 5
        bucket_start_ist = ist_dt.replace(minute=bucket_min, second=0, microsecond=0)
        bucket_start_utc = bucket_start_ist.astimezone(timezone.utc)

        cur = self.forming.get(symbol)
        completed_bar: dict[str, Any] | None = None
        if cur is not None and cur["timestamp"] < bucket_start_utc:
            cur["completed"] = True
            cur["available_at"] = cur["timestamp"] + timedelta(minutes=5)
            self.completed.append(cur)
            completed_bar = cur
            cur = None

        if cur is None:
            self.forming[symbol] = {
                "symbol": symbol,
                "timeframe": "5m",
                "timestamp": bucket_start_utc,
                "open": price,
                "high": price,
                "low": price,
                "close": price,
                "volume": volume,
                "completed": False,
            }
        else:
            cur["high"] = max(cur["high"], price)
            cur["low"] = min(cur["low"], price)
            cur["close"] = price
            cur["volume"] += volume
        return completed_bar
