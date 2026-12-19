import math
from typing import Sequence


def fit_linear_trendline(xs: Sequence[float], ys: Sequence[float]) -> tuple[float, float, float]:
    """Ordinary least squares y = slope * x + intercept; returns (slope, intercept, max_abs_residual)."""
    n = len(xs)
    if n < 2 or len(ys) != n:
        return 0.0, ys[0] if ys else 0.0, math.inf
    mx = sum(xs) / n
    my = sum(ys) / n
    denom = sum((x - mx) ** 2 for x in xs)
    if denom <= 1e-12:
        return 0.0, my, max(abs(y - my) for y in ys)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / denom
    intercept = my - slope * mx
    max_res = max(abs(y - (slope * x + intercept)) for x, y in zip(xs, ys))
    return slope, intercept, max_res


def project_trendline(slope: float, intercept: float, x: float) -> float:
    return slope * x + intercept


def trendline_intersection_x(s1: float, i1: float, s2: float, i2: float) -> float | None:
    if abs(s1 - s2) <= 1e-12:
        return None
    return (i2 - i1) / (s1 - s2)


def is_horizontal_level(ys: Sequence[float], tol_pct: float) -> tuple[bool, float]:
    if not ys:
        return False, 0.0
    mid = sum(ys) / len(ys)
    if abs(mid) <= 1e-9:
        return False, 0.0
    ok = all(abs(y - mid) / abs(mid) <= tol_pct for y in ys)
    return ok, mid


def convergence_ratio(
    u_slope: float,
    u_int: float,
    l_slope: float,
    l_int: float,
    x_start: float,
    x_end: float,
) -> float:
    w_start = project_trendline(u_slope, u_int, x_start) - project_trendline(l_slope, l_int, x_start)
    w_end = project_trendline(u_slope, u_int, x_end) - project_trendline(l_slope, l_int, x_end)
    if w_start <= 1e-9 or w_end <= 0.0:
        return 0.0
    return (w_start - w_end) / w_start


def divergence_ratio(
    u_slope: float,
    u_int: float,
    l_slope: float,
    l_int: float,
    x_start: float,
    x_end: float,
) -> float:
    w_start = project_trendline(u_slope, u_int, x_start) - project_trendline(l_slope, l_int, x_start)
    w_end = project_trendline(u_slope, u_int, x_end) - project_trendline(l_slope, l_int, x_end)
    if w_start <= 1e-9 or w_end <= w_start:
        return 0.0
    return (w_end - w_start) / w_start
