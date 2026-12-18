from typing import Any

from app.services.indicators.base import IndicatorDefinition, IndicatorFunc


class IndicatorRegistry:
    """Central registry of all deterministic indicator definitions and functions."""

    def __init__(self) -> None:
        self._definitions: dict[str, IndicatorDefinition] = {}
        self._calculators: dict[str, IndicatorFunc] = {}

    def register(self, definition: IndicatorDefinition, func: IndicatorFunc) -> None:
        self._definitions[definition.indicator_id] = definition
        self._calculators[definition.indicator_id] = func

    def get_definition(self, indicator_id: str) -> IndicatorDefinition:
        if indicator_id not in self._definitions:
            raise KeyError(f"Indicator '{indicator_id}' is not registered.")
        return self._definitions[indicator_id]

    def get_calculator(self, indicator_id: str) -> IndicatorFunc:
        if indicator_id not in self._calculators:
            raise KeyError(f"Indicator '{indicator_id}' is not registered.")
        return self._calculators[indicator_id]

    def list_definitions(self, category: str | None = None) -> list[dict[str, Any]]:
        defs = self._definitions.values()
        if category:
            defs = [d for d in defs if d.category == category]
        return [
            {
                "indicator_id": d.indicator_id,
                "name": d.name,
                "category": d.category,
                "input_fields": list(d.input_fields),
                "default_params": d.default_params,
                "warmup_periods": d.warmup_periods,
                "supported_timeframes": list(d.supported_timeframes),
                "output_fields": list(d.output_fields),
                "calculation_method": d.calculation_method,
                "version": d.version,
                "requires_volume": d.requires_volume,
                "missing_data_policy": d.missing_data_policy,
                "applicability": d.applicability,
            }
            for d in sorted(defs, key=lambda x: (x.category, x.indicator_id))
        ]


REGISTRY = IndicatorRegistry()
