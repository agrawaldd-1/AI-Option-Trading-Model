from typing import Literal

VixTrendState = Literal["RISING", "FALLING", "STABLE", "UNKNOWN"]
VolatilityRegime = Literal[
    "LOW_VOLATILITY",
    "NORMAL_VOLATILITY",
    "HIGH_VOLATILITY",
    "EXTREME_VOLATILITY",
    "EVENT_DRIVEN_VOLATILITY",
    "UNCERTAIN",
    "UNAVAILABLE",
]
IvRvClassification = Literal[
    "IV_RELATIVELY_LOW",
    "IV_RELATIVELY_NORMAL",
    "IV_RELATIVELY_HIGH",
    "UNAVAILABLE",
]
