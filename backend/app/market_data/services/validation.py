from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from app.market_data.schemas.candle import NormalizedCandle
from app.market_data.services.normalization import to_ist

TIMEFRAME_SECONDS = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "1h": 3600,
    "1d": 86400,
}


@dataclass
class ValidationSummary:
    total_records: int = 0
    valid_candles: list[NormalizedCandle] = field(default_factory=list)
    rejected_records: list[dict[str, str]] = field(default_factory=list)
    duplicate_count: int = 0
    missing_timestamp_count: int = 0
    invalid_ohlc_count: int = 0
    zero_volume_count: int = 0
    missing_oi_count: int = 0
    missing_greeks_count: int = 0
    gap_count: int = 0
    outlier_flags: list[dict[str, str]] = field(default_factory=list)
    validation_status: str = "VALID"


def is_valid_ohlc(candle: NormalizedCandle) -> bool:
    """Verify strict positive OHLC invariants."""
    if (
        candle.open <= 0
        or candle.high <= 0
        or candle.low <= 0
        or candle.close <= 0
    ):
        return False
    if candle.high < candle.low:
        return False
    if candle.high < candle.open or candle.high < candle.close:
        return False
    if candle.low > candle.open or candle.low > candle.close:
        return False
    return True


def validate_candles(
    candles: list[NormalizedCandle],
    reference_now: datetime | None = None,
) -> ValidationSummary:
    """Run OHLC, timestamp, duplicate, zero-volume, missing-field, and gap checks."""
    now_utc = reference_now or datetime.now(timezone.utc)
    summary = ValidationSummary(total_records=len(candles))

    if not candles:
        summary.validation_status = "UNAVAILABLE"
        return summary

    seen_timestamps: set[datetime] = set()
    accepted: list[NormalizedCandle] = []

    for candle in candles:
        if candle.timestamp > now_utc + timedelta(minutes=5):
            summary.missing_timestamp_count += 1
            summary.rejected_records.append(
                {
                    "timestamp": candle.timestamp.isoformat(),
                    "reason": "future_timestamp",
                }
            )
            continue

        if candle.timestamp in seen_timestamps:
            summary.duplicate_count += 1
            continue
        seen_timestamps.add(candle.timestamp)

        if not is_valid_ohlc(candle):
            summary.invalid_ohlc_count += 1
            summary.rejected_records.append(
                {
                    "timestamp": candle.timestamp.isoformat(),
                    "reason": "invalid_ohlc",
                }
            )
            continue

        if candle.volume == 0:
            summary.zero_volume_count += 1

        if candle.open_interest is None:
            summary.missing_oi_count += 1

        if (
            candle.implied_volatility is None
            and candle.delta is None
            and candle.gamma is None
            and candle.theta is None
            and candle.vega is None
        ):
            summary.missing_greeks_count += 1

        # Basic outlier flag: > 50% single-bar range relative to open
        if candle.open > 0 and (candle.high - candle.low) / candle.open > 0.5:
            summary.outlier_flags.append(
                {
                    "timestamp": candle.timestamp.isoformat(),
                    "flag": "extreme_intrabar_range",
                }
            )

        accepted.append(candle)

    accepted.sort(key=lambda c: c.timestamp)

    # Detect intraday gaps on the same IST trading date
    if len(accepted) > 1 and accepted[0].timeframe in ("1m", "5m", "15m", "1h"):
        expected_sec = TIMEFRAME_SECONDS[accepted[0].timeframe]
        for prev, curr in zip(accepted, accepted[1:]):
            prev_ist = to_ist(prev.timestamp)
            curr_ist = to_ist(curr.timestamp)
            if prev_ist.date() == curr_ist.date():
                diff_sec = (curr.timestamp - prev.timestamp).total_seconds()
                if diff_sec > expected_sec:
                    summary.gap_count += int(diff_sec // expected_sec) - 1

    summary.valid_candles = accepted
    if not accepted:
        summary.validation_status = "INVALID"
    elif summary.invalid_ohlc_count > 0 or summary.duplicate_count > 0 or summary.gap_count > 0:
        summary.validation_status = "INCOMPLETE"
    else:
        summary.validation_status = "VALID"

    return summary
