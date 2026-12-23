import math
from datetime import date, datetime, time, timezone
from typing import Any
from zoneinfo import ZoneInfo

from app.market_data.services.trading_calendar import is_nse_trading_day
from app.services.live_data.normalization import normalize_live_event_timestamps

IST = ZoneInfo("Asia/Kolkata")


class LiveTickProcessor:
    """
    Validates, deduplicates identical repeated messages, accepts genuine
    same-second ticks with distinct price/volume/depth/OI, preserves local
    receive ordering, and initializes cumulative volume cleanly on connect
    or session rollover without fabricating missing volume.
    """

    def __init__(self) -> None:
        self._last_ts_by_symbol: dict[str, datetime] = {}
        self._last_sig_by_symbol: dict[str, tuple[Any, ...]] = {}
        self._last_cum_vol_by_symbol: dict[str, int] = {}
        self._last_session_date_by_symbol: dict[str, date] = {}
        self._local_seq_by_symbol: dict[str, int] = {}
        self.duplicates_dropped = 0
        self.out_of_order_dropped = 0
        self.invalid_dropped = 0

    def reset_volume_baseline(self, symbol: str | None = None) -> None:
        """Reset cumulative volume baseline on reconnect so prior volume is not re-counted."""
        if symbol is None:
            self._last_cum_vol_by_symbol.clear()
        else:
            self._last_cum_vol_by_symbol.pop(symbol, None)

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
        provider_sequence: int | None = None,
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

        sig = (
            ex,
            round(float(ltp), 6),
            cumulative_volume,
            bid_price,
            ask_price,
            bid_quantity,
            ask_quantity,
            open_interest,
            provider_sequence,
        )

        prev = self._last_ts_by_symbol.get(symbol)
        if prev is not None:
            if ex < prev:
                self.out_of_order_dropped += 1
                return {"accepted": False, "reason": "OUT_OF_ORDER_TICK"}
            if ex == prev and self._last_sig_by_symbol.get(symbol) == sig:
                self.duplicates_dropped += 1
                return {"accepted": False, "reason": "DUPLICATE_TICK"}

        # Session rollover & cumulative volume initialization (never fabricate missing volume)
        sess_date = ist_dt.date()
        prev_sess = self._last_session_date_by_symbol.get(symbol)
        if prev_sess is not None and sess_date != prev_sess:
            self._last_cum_vol_by_symbol.pop(symbol, None)
        self._last_session_date_by_symbol[symbol] = sess_date

        delta_volume: int | None = None
        if cumulative_volume is not None:
            if cumulative_volume < 0:
                self.invalid_dropped += 1
                return {"accepted": False, "reason": "NEGATIVE_VOLUME"}
            prev_vol = self._last_cum_vol_by_symbol.get(symbol)
            if prev_vol is None:
                # First observed tick on connect/reconnect/rollover initializes baseline without dumping prior volume
                delta_volume = 0
            elif cumulative_volume >= prev_vol:
                delta_volume = cumulative_volume - prev_vol
            else:
                delta_volume = 0
            self._last_cum_vol_by_symbol[symbol] = cumulative_volume

        local_seq = self._local_seq_by_symbol.get(symbol, 0) + 1
        self._local_seq_by_symbol[symbol] = local_seq
        self._last_ts_by_symbol[symbol] = ex
        self._last_sig_by_symbol[symbol] = sig

        return {
            "accepted": True,
            "symbol": symbol,
            "ltp": float(ltp),
            "delta_volume": delta_volume,
            "cumulative_volume": cumulative_volume,
            "open_interest": open_interest,
            "local_sequence": local_seq,
            "provider_sequence": provider_sequence,
            **ts_meta,
        }
