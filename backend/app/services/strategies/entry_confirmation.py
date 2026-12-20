from typing import Any

from app.services.patterns.geometry import CandleBar
from app.services.strategies.base import DirectionalBias


def check_5m_entry_confirmation(
    bar: CandleBar,
    direction: DirectionalBias,
    features_5m: dict[str, Any] | None = None,
    candlestick_patterns_5m: list[dict[str, Any]] | None = None,
) -> tuple[bool, list[str]]:
    """
    Verify completed 5M candle confirms entry direction without look-ahead.
    Bullish entry requires close > open (or confirmed bullish candlestick pattern);
    Bearish entry requires close < open (or confirmed bearish candlestick pattern).
    """
    if direction not in ("BULLISH", "BEARISH"):
        return False, ["INVALID_DIRECTION"]

    ev: list[str] = []
    if direction == "BULLISH":
        candle_ok = bar.close > bar.open
        pat_ok = any(
            p.get("direction") == "BULLISH" and p.get("confirmation_status") == "CONFIRMED"
            for p in (candlestick_patterns_5m or [])
        )
        if candle_ok:
            ev.append("5m_bullish_close")
        if pat_ok:
            ev.append("5m_bullish_candlestick_confirmed")
        if not (candle_ok or pat_ok):
            return False, ["5M_BULLISH_CONFIRMATION_FAILED"]
        if features_5m and features_5m.get("ema_ribbon_alignment") == "BEARISH":
            return False, ["5M_EMA_RIBBON_OPPOSES_BULLISH"]
        return True, ev

    candle_ok = bar.close < bar.open
    pat_ok = any(
        p.get("direction") == "BEARISH" and p.get("confirmation_status") == "CONFIRMED"
        for p in (candlestick_patterns_5m or [])
    )
    if candle_ok:
        ev.append("5m_bearish_close")
    if pat_ok:
        ev.append("5m_bearish_candlestick_confirmed")
    if not (candle_ok or pat_ok):
        return False, ["5M_BEARISH_CONFIRMATION_FAILED"]
    if features_5m and features_5m.get("ema_ribbon_alignment") == "BULLISH":
        return False, ["5M_EMA_RIBBON_OPPOSES_BEARISH"]
    return True, ev
