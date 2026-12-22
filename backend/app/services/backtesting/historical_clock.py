from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.services.backtesting.schemas import EVENT_ORDER

_ORDER_RANK = {name: idx for idx, name in enumerate(EVENT_ORDER)}


@dataclass(order=True)
class ClockEvent:
    timestamp: datetime
    rank: int
    seq: int
    event_type: str = field(compare=False)
    payload: dict[str, Any] = field(compare=False, default_factory=dict)


class HistoricalClock:
    """Deterministic chronological event queue preserving strict causal EVENT_ORDER."""

    def __init__(self) -> None:
        self._events: list[ClockEvent] = []
        self._seq = 0

    def push(self, timestamp: datetime, event_type: str, payload: dict[str, Any] | None = None) -> None:
        if event_type not in _ORDER_RANK:
            raise ValueError(f"Unsupported backtest clock event: {event_type}")
        self._seq += 1
        self._events.append(
            ClockEvent(
                timestamp=timestamp,
                rank=_ORDER_RANK[event_type],
                seq=self._seq,
                event_type=event_type,
                payload=payload or {},
            )
        )

    def iter_sorted(self) -> list[ClockEvent]:
        return sorted(self._events)
