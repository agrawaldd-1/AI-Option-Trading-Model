from typing import Any


def analyze_drawdowns(equity_curve: list[dict[str, Any]]) -> dict[str, Any]:
    if not equity_curve:
        return {"max_drawdown_pct": None, "points_count": 0}
    max_dd = max(float(pt.get("drawdown_pct", 0.0)) for pt in equity_curve)
    return {"max_drawdown_pct": round(max_dd, 6), "points_count": len(equity_curve)}
