from datetime import datetime
from typing import Any

from app.services.live_data.normalization import normalize_live_event_timestamps


class LiveTickProcessor:
    """Deduplicates and rejects out-of-order ticks per instrument symbol."""

    def __init__(self) -> None:
        self._last_ts_by_symbol: dict[str, datetime] = {}
        self.duplicates_dropped = 0
        self.out_of_order_dropped = 0

    def process_tick(self, symbol: str, exchange_timestamp: datetime | None, ltp: float) -> dict[str, Any]:
        ts_meta = normalize_live_event_timestamps(exchange_timestamp=exchange_timestamp)
        if not ts_meta["valid"]:
            return {"accepted": False, "reason": ts_meta["reason"]}
        if ltp <= 0:
            return {"accepted": False, "reason": "NON_POSITIVE_LTP"}
        ex = ts_meta["exchange_timestamp"]
        prev = self._last_ts_by_symbol.get(symbol)
        if prev is not None:
            if ex == prev:
                self.duplicates_dropped += 1
                return {"accepted": False, "reason": "DUPLICATE_TICK"}
            if ex < prev:
                self.out_of_order_dropped += 1
                return {"accepted": False, "reason": "OUT_OF_ORDER_TICK"}
        self._last_ts_by_symbol[symbol] = ex
        return {"accepted": True, "symbol": symbol, "ltp": ltp, **ts_meta}
