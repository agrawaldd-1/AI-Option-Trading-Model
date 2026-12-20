from typing import Any, Callable

from app.services.strategies.schemas import StrategyCandidate, StrategyDefinition

StrategyEvaluatorFn = Callable[[dict[str, Any], dict[str, Any]], StrategyCandidate | None]


class StrategyRegistry:
    def __init__(self) -> None:
        self._defs: dict[str, StrategyDefinition] = {}
        self._evaluators: dict[str, StrategyEvaluatorFn] = {}

    def register(self, defn: StrategyDefinition, fn: StrategyEvaluatorFn) -> None:
        self._defs[defn.strategy_name] = defn
        self._evaluators[defn.strategy_name] = fn

    def list_definitions(self) -> list[dict[str, Any]]:
        return [
            {
                "strategy_name": d.strategy_name,
                "category": d.category,
                "description": d.description,
                "version": d.version,
            }
            for d in self._defs.values()
        ]

    def get_definition(self, name: str) -> StrategyDefinition:
        return self._defs[name]

    def get_evaluator(self, name: str) -> StrategyEvaluatorFn:
        return self._evaluators[name]


STRATEGY_REGISTRY = StrategyRegistry()
