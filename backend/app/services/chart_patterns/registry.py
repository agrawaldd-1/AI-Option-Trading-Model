from typing import Any

from app.services.chart_patterns.base import ChartDetectorFunc, ChartPatternDefinition


class ChartPatternRegistry:
    """Central registry of all 18 deterministic chart pattern detectors."""

    def __init__(self) -> None:
        self._defs: dict[str, ChartPatternDefinition] = {}
        self._detectors: dict[str, ChartDetectorFunc] = {}

    def register(self, definition: ChartPatternDefinition, detector: ChartDetectorFunc) -> None:
        self._defs[definition.pattern_type] = definition
        self._detectors[definition.pattern_type] = detector

    def get_definition(self, name: str) -> ChartPatternDefinition:
        if name not in self._defs:
            raise KeyError(f"Chart pattern '{name}' is not registered.")
        return self._defs[name]

    def get_detector(self, name: str) -> ChartDetectorFunc:
        if name not in self._detectors:
            raise KeyError(f"Chart pattern '{name}' is not registered.")
        return self._detectors[name]

    def list_definitions(self, category: str | None = None) -> list[dict[str, Any]]:
        items = list(self._defs.values())
        if category:
            items = [d for d in items if d.category == category.upper()]
        return [
            {
                "pattern_type": d.pattern_type,
                "category": d.category,
                "direction_hypothesis": d.direction_hypothesis,
                "required_swings": d.required_swings,
                "version": d.version,
                "description": d.description,
            }
            for d in sorted(items, key=lambda x: (x.category, x.pattern_type))
        ]


CHART_PATTERN_REGISTRY = ChartPatternRegistry()
