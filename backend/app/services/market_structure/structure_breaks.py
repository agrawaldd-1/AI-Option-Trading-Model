from app.services.market_structure.base import StructureEventRecord, StructureState, SwingPointRecord
from app.services.market_structure.configuration import StructureBreakConfig
from app.services.patterns.geometry import CandleBar


def evaluate_structure_breaks(
    bar: CandleBar,
    timeframe: str,
    prior_state: StructureState,
    last_sh: SwingPointRecord | None,
    last_sl: SwingPointRecord | None,
    protected_sh: SwingPointRecord | None,
    protected_sl: SwingPointRecord | None,
    atr: float | None,
    cfg: StructureBreakConfig,
) -> tuple[list[StructureEventRecord], StructureState]:
    """
    Detect closing-price BOS and CHoCH against previously confirmed swings.
    Rejects wick-only breaches and prevents duplicate breaks on already-broken swings.
    """
    events: list[StructureEventRecord] = []
    new_state: StructureState = prior_state

    def _min_break(level: float) -> float:
        atr_b = (atr * cfg.min_break_atr) if (atr and atr > 0) else 0.0
        pct_b = abs(level) * cfg.min_break_pct
        return max(atr_b, pct_b)

    # Bullish break check: close strictly above confirmed swing high + tolerance
    if last_sh is not None and not last_sh.is_broken:
        tol = _min_break(last_sh.price)
        if bar.close > last_sh.price + tol:
            last_sh.is_broken = True
            is_choch = prior_state == "BEARISH" and (
                protected_sh is None or last_sh.uid == protected_sh.uid or bar.close > protected_sh.price + tol
            )
            ev_type = "CHOCH" if is_choch else "BOS"
            new_state = "TRANSITIONING" if is_choch else "BULLISH"
            events.append(
                StructureEventRecord(
                    uid=f"{ev_type}:BULLISH:{timeframe}:{bar.timestamp.isoformat()}",
                    event_type=ev_type,
                    direction="BULLISH",
                    origin_timestamp=last_sh.pivot_timestamp,
                    detected_at=bar.candle_close_time,
                    confirmed_at=bar.candle_close_time,
                    available_at=bar.candle_close_time,
                    reference_level=last_sh.price,
                    break_price=bar.close,
                    reference_swing_uid=last_sh.uid,
                    prior_structure=prior_state,
                    resulting_structure=new_state,
                    evidence=[
                        f"close={bar.close:.2f} > swing_high={last_sh.price:.2f} + tol={tol:.2f}",
                        f"confirm_candle={bar.timestamp.isoformat()}",
                    ],
                )
            )

    # Bearish break check: close strictly below confirmed swing low - tolerance
    if last_sl is not None and not last_sl.is_broken:
        tol = _min_break(last_sl.price)
        if bar.close < last_sl.price - tol:
            last_sl.is_broken = True
            is_choch = prior_state == "BULLISH" and (
                protected_sl is None or last_sl.uid == protected_sl.uid or bar.close < protected_sl.price - tol
            )
            ev_type = "CHOCH" if is_choch else "BOS"
            new_state = "TRANSITIONING" if is_choch else "BEARISH"
            events.append(
                StructureEventRecord(
                    uid=f"{ev_type}:BEARISH:{timeframe}:{bar.timestamp.isoformat()}",
                    event_type=ev_type,
                    direction="BEARISH",
                    origin_timestamp=last_sl.pivot_timestamp,
                    detected_at=bar.candle_close_time,
                    confirmed_at=bar.candle_close_time,
                    available_at=bar.candle_close_time,
                    reference_level=last_sl.price,
                    break_price=bar.close,
                    reference_swing_uid=last_sl.uid,
                    prior_structure=prior_state,
                    resulting_structure=new_state,
                    evidence=[
                        f"close={bar.close:.2f} < swing_low={last_sl.price:.2f} - tol={tol:.2f}",
                        f"confirm_candle={bar.timestamp.isoformat()}",
                    ],
                )
            )

    return events, new_state
