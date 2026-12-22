import math
from datetime import datetime, time, timezone
from typing import Any
from zoneinfo import ZoneInfo

from app.market_data.services.trading_calendar import is_nse_trading_day
from app.services.live_data.normalization import normalize_live_event_timestamps

IST = ZoneInfo("Asia/Kolkata")


class LiveTickProcessor:
    """
    Validates, deduplicates, resolves cumulative volume deltas, and rejects
    out-of-order, conflicting, non-finite, or out-of-session ticks per symbol.
    """

    def __init__(self) -> None:
        self._last_ts_by_symbol: dict[str, datetime] = {}
        self._last_ltp_by_symbol: dict[str, float] = {}
        self._last_cum_vol_by_symbol: dict[str, int] = {}
        self.duplicates_dropped = 0
        self.conflicts_dropped = 0
        self.out_of_order_dropped = 0
        self.invalid_dropped = 0

    def process_tick(
        self,
        symbol: str,
        exchange_timestamp: datetime | None,
        ltp: float,
        *,
        received_at: datetime | None = None,
        cumulative_volume: int | None = None,
        bid_price: float | None = None,
        ask_price: float | None = None,
        bid_quantity: int | None = None,
        ask_quantity: int | None = None,
        open_interest: int | None = None,
    ) -> dict[str, Any]:
        if not symbol or not isinstance(symbol, str):
            self.invalid_dropped += 1
            return {"accepted": False, "reason": "INVALID_SYMBOL"}

        ts_meta = normalize_live_event_timestamps(
            exchange_timestamp=exchange_timestamp,
            received_at=received_at,
        )
        if not ts_meta["valid"]:
            self.invalid_dropped += 1
            return {"accepted": False, "reason": ts_meta["reason"]}

        if not isinstance(ltp, (int, float)) or not math.isfinite(ltp) or ltp <= 0:
            self.invalid_dropped += 1
            return {"accepted": False, "reason": "NON_POSITIVE_OR_NON_FINITE_LTP"}

        if bid_price is not None and (not math.isfinite(bid_price) or bid_price < 0):
            self.invalid_dropped += 1
            return {"accepted": False, "reason": "INVALID_BID_PRICE"}
        if ask_price is not None and (not math.isfinite(ask_price) or ask_price < 0):
            self.invalid_dropped += 1
            return {"accepted": False, "reason": "INVALID_ASK_PRICE"}
        if bid_price is not None and ask_price is not None and ask_price < bid_price:
            self.invalid_dropped += 1
            return {"accepted": False, "reason": "CROSSED_BID_ASK"}
        if bid_quantity is not None and bid_quantity < 0:
            self.invalid_dropped += 1
            return {"accepted": False, "reason": "NEGATIVE_BID_QUANTITY"}
        if ask_quantity is not None and ask_quantity < 0:
            self.invalid_dropped += 1
            return {"accepted": False, "reason": "NEGATIVE_ASK_QUANTITY"}
        if open_interest is not None and open_interest < 0:
            self.invalid_dropped += 1
            return {"accepted": False, "reason": "NEGATIVE_OI"}

        ex: datetime = ts_meta["exchange_timestamp"]
        ist_dt = ex.astimezone(IST)
        if not is_nse_trading_day(ist_dt.date()) or not (time(9, 15) <= ist_dt.time() <= time(15, 30)):
            self.invalid_dropped += 1
            return {"accepted": False, "reason": "OUTSIDE_NSE_TRADING_SESSION"}

        prev = self._last_ts_by_symbol.get(symbol)
        if prev is not None:
            if ex == prev:
                prev_ltp = self._last_ltp_by_symbol.get(symbol)
                if prev_ltp is not None and abs(prev_ltp - float(ltp)) > 1e-9:
                    self.conflicts_dropped += 1
                    return {"accepted": False, "reason": "CONFLICTING_TICK"}
                self.duplicates_dropped += 1
                return {"accepted": False, "reason": "DUPLICATE_TICK"}
            if ex < prev:
                self.out_of_order_dropped += 1
                return {"accepted": False, "reason": "OUT_OF_ORDER_TICK"}

        delta_volume = 0
        if cumulative_volume is not None:
            if cumulative_volume < 0:
                self.invalid_dropped += 1
                return {"accepted": False, "reason": "NEGATIVE_VOLUME"}
            prev_vol = self._last_cum_vol_by_symbol.get(symbol)
            if prev_vol is None:
                delta_volume = cumulative_volume
            elif cumulative_volume >= prev_vol:
                delta_volume = cumulative_volume - prev_vol
            else:
                delta_volume = 0
            self._last_cum_vol_by_symbol[symbol] = cumulative_volume

        self._last_ts_by_symbol[symbol] = ex
        self._last_ltp_by_symbol[symbol] = float(ltp)
        return {
            "accepted": True,
            "symbol": symbol,
            "ltp": float(ltp),
            "delta_volume": delta_volume,
            "cumulative_volume": cumulative_volume,
            "open_interest": open_interest,
            **ts_meta,
        }
