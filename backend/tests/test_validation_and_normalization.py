from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.market_data.schemas.candle import NormalizedCandle
from app.market_data.services.normalization import ensure_utc, is_within_nse_session
from app.market_data.services.validation import validate_candles


def _candle(ts: datetime, o="100", h="105", l="98", c="102", vol=100, oi=None) -> NormalizedCandle:
    return NormalizedCandle(
        provider="fyers",
        symbol="NSE:NIFTY50-INDEX",
        timeframe="5m",
        timestamp=ts,
        open=Decimal(o),
        high=Decimal(h),
        low=Decimal(l),
        close=Decimal(c),
        volume=vol,
        open_interest=oi,
    )


def test_ist_to_utc_conversion_and_session_check() -> None:
    ist_naive = datetime(2025, 11, 27, 9, 20)  # Thursday 09:20 IST
    utc_dt = ensure_utc(ist_naive, source_tz="Asia/Kolkata")
    assert utc_dt.tzinfo == timezone.utc
    assert utc_dt.hour == 3 and utc_dt.minute == 50
    assert is_within_nse_session(utc_dt) is True


def test_validation_detects_invalid_ohlc_duplicates_gaps_and_zero_volume() -> None:
    base = datetime(2025, 11, 27, 3, 45, tzinfo=timezone.utc)
    candles = [
        _candle(base, vol=0),  # valid OHLC, zero volume
        _candle(base, vol=10),  # duplicate timestamp
        _candle(base + timedelta(minutes=5), o="100", h="95", l="98", c="99"),  # invalid high < low
        _candle(base + timedelta(minutes=15), vol=250, oi=10000),  # 10-min gap (1 missing 5m bar)
    ]

    summary = validate_candles(candles, reference_now=base + timedelta(hours=1))
    assert summary.total_records == 4
    assert summary.duplicate_count == 1
    assert summary.invalid_ohlc_count == 1
    assert summary.zero_volume_count == 1
    assert summary.missing_oi_count == 1
    assert summary.missing_greeks_count == 2
    assert summary.gap_count >= 1
    assert len(summary.valid_candles) == 2
    assert summary.validation_status == "INCOMPLETE"


def test_daily_options_eod_preserves_zero_volume_settlement_rows() -> None:
    ts = datetime(2023, 12, 18, 10, 0, tzinfo=timezone.utc)
    eod_zero_vol = NormalizedCandle(
        provider="nse_bhavcopy",
        symbol="NIFTY_2023-12-21_18200.0_CE",
        timeframe="1d",
        timestamp=ts,
        open=Decimal("0.0"),
        high=Decimal("0.0"),
        low=Decimal("0.0"),
        close=Decimal("1699.8"),
        volume=0,
        open_interest=0,
    )

    strict_res = validate_candles([eod_zero_vol], policy="strict_ohlc")
    assert strict_res.invalid_ohlc_count == 1
    assert len(strict_res.valid_candles) == 0

    eod_res = validate_candles([eod_zero_vol], policy="daily_options_eod")
    assert eod_res.invalid_ohlc_count == 0
    assert eod_res.eod_settlement_only_count == 1
    assert eod_res.zero_volume_count == 1
    assert len(eod_res.valid_candles) == 1
    assert eod_res.validation_status == "VALID"
