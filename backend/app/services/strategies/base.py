from typing import Literal

SignalDecision = Literal["BUY_CE", "BUY_PE", "NO_TRADE"]
DirectionalBias = Literal["BULLISH", "BEARISH", "NEUTRAL", "UNCERTAIN"]
SignalLifecycleStatus = Literal["GENERATED", "ACTIVE", "EXPIRED", "INVALIDATED", "SUPERSEDED"]
ResearchProfile = Literal[
    "SPOT_RESEARCH_BASELINE",
    "DERIVATIVES_ENRICHED_RESEARCH",
    "LIVE_EXECUTION_REQUIRED",
]
