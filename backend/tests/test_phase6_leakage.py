from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.services.intraday_setups.configuration import load_intraday_setups_config
from app.services.intraday_setups.engine import scan_intraday_setups
from app.services.intraday_setups.quality import audit_structure_and_setups_quality
from app.services.market_structure.configuration import load_market_structure_config
from app.services.market_structure.engine import run_market_structure_engine
from app.services.patterns.geometry import CandleBar

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _b(idx: int, o: float, h: float, l: float, c: float) -> CandleBar:
    ts = (datetime(2025, 11, 27, 9, 15, tzinfo=IST) + timedelta(minutes=5 * idx)).astimezone(UTC)
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=5), open=o, high=h, low=l, close=c)


def test_phase6_full_vs_prefix_parity_and_future_mutation_invariance() -> None:
    ms_cfg = load_market_structure_config()
    st_cfg = load_intraday_setups_config()

    bars = [_b(i, 100 + (i % 5) * 2, 105 + (i % 5) * 2, 98 + (i % 5) * 2, 102 + (i % 5) * 2) for i in range(40)]
    feat_fn = lambda _: {"atr_14": 4.0, "pdh": 106.0, "pdl": 97.0, "pdc": 100.0, "ema_21": 102.0}

    ms_full = run_market_structure_engine(bars, "NSE:NIFTY50-INDEX", "5m", ms_cfg, feat_fn)
    st_full, st_events = scan_intraday_setups(
        bars, "NSE:NIFTY50-INDEX", "5m", st_cfg,
        feature_lookup=feat_fn,
        structure_snapshots=ms_full.snapshots,
        structure_events=ms_full.events,
    )
    qual = audit_structure_and_setups_quality(
        bars, "5m", ms_cfg, st_cfg, ms_full, st_full, setup_events=st_events, feature_lookup=feat_fn
    )
    assert qual["quality_audit_status"] == "PASSED"
    assert qual["prefix_parity_passed"] is True
    assert qual["timestamp_violations"] == 0

    # Future mutation invariance: mutating bars[25:] must NOT change anything available <= bars[20].candle_close_time
    mutated = [*bars[:21], *[_b(i, 500, 520, 490, 510) for i in range(21, 40)]]
    ms_mut = run_market_structure_engine(mutated, "NSE:NIFTY50-INDEX", "5m", ms_cfg, feat_fn)
    cutoff = bars[20].candle_close_time
    assert [s.uid for s in ms_full.swings if s.available_at <= cutoff] == [
        s.uid for s in ms_mut.swings if s.available_at <= cutoff
    ]
    assert [z.uid for z in ms_full.zones if z.available_at <= cutoff] == [
        z.uid for z in ms_mut.zones if z.available_at <= cutoff
    ]
