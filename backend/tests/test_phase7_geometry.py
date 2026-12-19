from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

import app.services.chart_patterns  # noqa: F401
from app.services.chart_patterns.configuration import ChartPatternsConfig, load_chart_patterns_config
from app.services.chart_patterns.geometry import fit_quadratic_curve, pct_diff, retracement_ratio
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.chart_patterns.trendlines import convergence_ratio, fit_linear_trendline, trendline_intersection_x

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def test_chart_pattern_registry_and_yaml_config() -> None:
    cfg = load_chart_patterns_config()
    defs = CHART_PATTERN_REGISTRY.list_definitions()
    assert len(defs) == 18
    assert cfg.version == "1.0.1"
    assert cfg.source_versions.features == "1.0.1"
    assert cfg.source_versions.market_structure == "1.0.1"

    # Invalid extra param rejected
    raw = cfg.model_dump()
    raw["patterns"]["DOUBLE_TOP"]["min_duration_bars"] = 200
    with pytest.raises(ValidationError):
        ChartPatternsConfig(**raw)


def test_linear_trendline_convergence_and_quadratic_curve() -> None:
    slope, intercept, res = fit_linear_trendline([0.0, 2.0, 4.0], [100.0, 104.0, 108.0])
    assert abs(slope - 2.0) < 1e-6
    assert abs(intercept - 100.0) < 1e-6
    assert res < 1e-6

    conv = convergence_ratio(-1.0, 120.0, 1.0, 100.0, 0.0, 5.0)
    assert conv > 0.0
    ix = trendline_intersection_x(-1.0, 120.0, 1.0, 100.0)
    assert ix is not None and abs(ix - 10.0) < 1e-6

    # Concave-up parabola y = (x - 5)^2 + 100
    xs = [float(x) for x in range(11)]
    ys = [(x - 5.0) ** 2 + 100.0 for x in xs]
    a, b, c, rmse = fit_quadratic_curve(xs, ys)
    assert a > 0.9 and rmse < 1e-6
    assert pct_diff(100.0, 100.5) < 0.01
    assert abs(retracement_ratio(100.0, 120.0, 110.0) - 0.5) < 1e-6
