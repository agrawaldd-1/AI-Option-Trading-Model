from typing import Literal

SignalDecision = Literal["BUY_CE", "BUY_PE", "NO_TRADE"]
DirectionalBias = Literal["BULLISH", "BEARISH", "NEUTRAL", "UNCERTAIN"]
SignalLifecycleStatus = Literal["GENERATED", "ACTIVE", "EXPIRED", "INVALIDATED", "SUPERSEDED"]
