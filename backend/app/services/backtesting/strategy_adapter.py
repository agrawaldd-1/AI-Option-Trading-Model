from typing import Any


def adapt_strategy_signal(strategy_name: str, strategy_direction: str, source_episode_key: str) -> dict[str, Any]:
    return {
        "strategy_name": strategy_name,
        "strategy_direction": strategy_direction,
        "source_episode_key": source_episode_key,
        "eligible": strategy_direction in ("BUY_CE", "BUY_PE"),
    }
