from typing import Any

from app.services.patterns.base import DetectorFunc, PatternDefinition


class PatternRegistry:
    """Central registry of all 23 deterministic candlestick pattern detectors."""

    def __init__(self) -> None:
        self._defs: dict[str, PatternDefinition] = {}
        self._detectors: dict[str, DetectorFunc] = {}

    def register(self, definition: PatternDefinition, detector: DetectorFunc) -> None:
        self._defs[definition.pattern_name] = definition
        self._detectors[definition.pattern_name] = detector

    def get_definition(self, name: str) -> PatternDefinition:
        if name not in self._defs:
            raise KeyError(f"Pattern '{name}' is not registered.")
        return self._defs[name]

    def get_detector(self, name: str) -> DetectorFunc:
        if name not in self._detectors:
            raise KeyError(f"Pattern '{name}' is not registered.")
        return self._detectors[name]

    def list_definitions(self, direction: str | None = None) -> list[dict[str, Any]]:
        items = self._defs.values()
        if direction:
            items = [d for d in items if d.direction == direction.upper()]
        return [
            {
                "pattern_name": d.pattern_name,
                "pattern_family": d.pattern_family,
                "direction": d.direction,
                "required_candles": d.required_candles,
                "version": d.version,
                "description": d.description,
            }
            for d in sorted(items, key=lambda x: (x.direction, x.pattern_name))
        ]


PATTERN_REGISTRY = PatternRegistry()
