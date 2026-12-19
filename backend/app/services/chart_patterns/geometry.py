import math
from typing import Sequence


def pct_diff(a: float, b: float) -> float:
    denom = max(abs(a), abs(b), 1e-9)
    return abs(a - b) / denom


def atr_distance(a: float, b: float, atr: float) -> float:
    if atr <= 0:
        return math.inf
    return abs(a - b) / atr


def retracement_ratio(start_price: float, end_price: float, pull_price: float) -> float:
    impulse = abs(end_price - start_price)
    if impulse <= 1e-9:
        return math.inf
    return abs(end_price - pull_price) / impulse


def symmetry_score(left_span: float, right_span: float) -> float:
    hi = max(left_span, right_span, 1e-9)
    lo = min(left_span, right_span)
    return round(max(0.0, min(1.0, lo / hi)), 4)


def fit_quadratic_curve(xs: Sequence[float], ys: Sequence[float]) -> tuple[float, float, float, float]:
    """
    Fit y = a*x^2 + b*x + c via least squares.
    Returns (a, b, c, rmse). Positive `a` = concave-up (Rounding Bottom); negative `a` = concave-down (Rounding Top).
    """
    n = len(xs)
    if n < 3 or len(ys) != n:
        return 0.0, 0.0, 0.0, math.inf

    # Center x for numerical stability
    mx = sum(xs) / n
    xc = [x - mx for x in xs]
    s0 = float(n)
    s1 = sum(xc)
    s2 = sum(x * x for x in xc)
    s3 = sum(x ** 3 for x in xc)
    s4 = sum(x ** 4 for x in xc)

    sy = sum(ys)
    sxy = sum(x * y for x, y in zip(xc, ys))
    sx2y = sum((x * x) * y for x, y in zip(xc, ys))

    # 3x3 Gaussian elimination
    mat = [
        [s4, s3, s2, sx2y],
        [s3, s2, s1, sxy],
        [s2, s1, s0, sy],
    ]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(mat[r][col]))
        mat[col], mat[piv] = mat[piv], mat[col]
        if abs(mat[col][col]) < 1e-12:
            return 0.0, 0.0, 0.0, math.inf
        div = mat[col][col]
        for j in range(col, 4):
            mat[col][j] /= div
        for r in range(3):
            if r != col:
                factor = mat[r][col]
                for j in range(col, 4):
                    mat[r][j] -= factor * mat[col][j]

    a, b_c, c_c = mat[0][3], mat[1][3], mat[2][3]
    # Uncenter: a*(x-mx)^2 + b_c*(x-mx) + c_c
    b = b_c - 2.0 * a * mx
    c = a * mx * mx - b_c * mx + c_c

    preds = [a * (x * x) + b * x + c for x in xs]
    rmse = math.sqrt(sum((y - p) ** 2 for y, p in zip(ys, preds)) / n)
    return a, b, c, rmse
