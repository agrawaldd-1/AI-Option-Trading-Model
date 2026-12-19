from typing import Any

from app.services.intraday_setups.base import SetupDefinition, SetupDetectorFunc


class SetupRegistry:
    """Central registry of all 15 deterministic intraday research setups."""

    def __init__(self) -> None:
        self._defs: dict[str, SetupDefinition] = {}
        self._detectors: dict[str, SetupDetectorFunc] = {}

    def register(self, definition: SetupDefinition, detector: SetupDetectorFunc) -> None:
        self._defs[definition.setup_name] = definition
        self._detectors[definition.setup_name] = detector

    def get_definition(self, name: str) -> SetupDefinition:
        if name not in self._defs:
            raise KeyError(f"Setup '{name}' is not registered.")
        return self._defs[name]

    def get_detector(self, name: str) -> SetupDetectorFunc:
        if name not in self._detectors:
            raise KeyError(f"Setup '{name}' is not registered.")
        return self._detectors[name]

    def list_definitions(self) -> list[dict[str, Any]]:
        return [
            {
                "setup_name": d.setup_name,
                "setup_group": d.setup_group,
                "directional_hypothesis": d.directional_hypothesis,
                "required_regime": d.required_regime,
                "required_data": list(d.required_data),
                "version": d.version,
                "description": d.description,
            }
            for d in sorted(self._defs.values(), key=lambda x: (x.setup_group, x.setup_name))
        ]


SETUP_REGISTRY = SetupRegistry()
