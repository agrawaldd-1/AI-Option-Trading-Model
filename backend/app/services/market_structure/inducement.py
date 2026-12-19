from typing import Sequence

from app.services.market_structure.base import StructureEventRecord, StructureState, SwingPointRecord
from app.services.market_structure.configuration import InducementConfig
from app.services.patterns.geometry import CandleBar


def detect_inducement_at_bar(
    bars: Sequence[CandleBar],
    bar_idx: int,
    timeframe: str,
    prior_state: StructureState,
    internal_swing: SwingPointRecord | None,
    cfg: InducementConfig,
) -> list[StructureEventRecord]:
    """
    V1 objective Inducement research definition:
    In an established BULLISH/BEARISH structure, an internal swing is breached and
    reclaimed within min_reclaim_bars without breaking the broader protected swing.
    """
    if internal_swing is None or prior_state not in ("BULLISH", "BEARISH"):
        return []
    bar = bars[bar_idx]
    if internal_swing.available_at >= bar.candle_close_time:
        return []
    if bar_idx < cfg.min_reclaim_bars:
        return []

    lookback = bars[max(0, bar_idx - cfg.min_reclaim_bars) : bar_idx]
    events: list[StructureEventRecord] = []

    if prior_state == "BULLISH" and internal_swing.swing_type == "SWING_LOW":
        breached = any(b.low < internal_swing.price for b in lookback)
        if breached and bar.close > internal_swing.price:
            events.append(
                StructureEventRecord(
                    uid=f"INDUCEMENT:BULLISH:{timeframe}:{bar.timestamp.isoformat()}",
                    event_type="INDUCEMENT",
                    direction="BULLISH",
                    origin_timestamp=internal_swing.pivot_timestamp,
                    detected_at=bar.candle_close_time,
                    confirmed_at=bar.candle_close_time,
                    available_at=bar.candle_close_time,
                    reference_level=internal_swing.price,
                    break_price=min(b.low for b in lookback),
                    reference_swing_uid=internal_swing.uid,
                    prior_structure=prior_state,
                    resulting_structure=prior_state,
                    evidence=[f"internal_low={internal_swing.price:.2f} breached and reclaimed at close={bar.close:.2f}"],
                )
            )
    elif prior_state == "BEARISH" and internal_swing.swing_type == "SWING_HIGH":
        breached = any(b.high > internal_swing.price for b in lookback)
        if breached and bar.close < internal_swing.price:
            events.append(
                StructureEventRecord(
                    uid=f"INDUCEMENT:BEARISH:{timeframe}:{bar.timestamp.isoformat()}",
                    event_type="INDUCEMENT",
                    direction="BEARISH",
                    origin_timestamp=internal_swing.pivot_timestamp,
                    detected_at=bar.candle_close_time,
                    confirmed_at=bar.candle_close_time,
                    available_at=bar.candle_close_time,
                    reference_level=internal_swing.price,
                    break_price=max(b.high for b in lookback),
                    reference_swing_uid=internal_swing.uid,
                    prior_structure=prior_state,
                    resulting_structure=prior_state,
                    evidence=[f"internal_high={internal_swing.price:.2f} breached and reclaimed at close={bar.close:.2f}"],
                )
            )

    return events
