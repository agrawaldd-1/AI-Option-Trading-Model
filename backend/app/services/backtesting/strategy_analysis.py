from collections import defaultdict
from typing import Any


def compute_subgroup_breakdown(trades: list[dict[str, Any]], key_field: str, min_reliable: int = 30) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for t in trades:
        if t.get("status") == "CLOSED":
            groups[str(t.get(key_field) or "UNKNOWN")].append(t)
    out: list[dict[str, Any]] = []
    for k, grp in sorted(groups.items()):
        net = sum(float(x.get("net_pnl_inr") or 0.0) for x in grp)
        wins = sum(1 for x in grp if float(x.get("net_pnl_inr") or 0.0) > 0)
        out.append(
            {
                "group": k,
                "trades_count": len(grp),
                "win_rate": round(wins / len(grp), 4),
                "net_pnl_inr": round(net, 2),
                "insufficient_sample": len(grp) < min_reliable,
            }
        )
    return out
