from app.services.patterns.geometry import CandleBar


def compute_excursions(
    bars: list[CandleBar],
    idx: int,
    horizon_bars: int,
) -> tuple[float, float, float]:
    """Compute MFE, MAE, and future range % over [idx+1 .. idx+horizon_bars]."""
    p0 = bars[idx].close
    window = bars[idx + 1 : idx + horizon_bars + 1]
    max_h = max(b.high for b in window)
    min_l = min(b.low for b in window)
    mfe = (max_h - p0) / p0
    mae = (min_l - p0) / p0
    rng = (max_h - min_l) / p0
    return round(mfe, 6), round(mae, 6), round(rng, 6)
