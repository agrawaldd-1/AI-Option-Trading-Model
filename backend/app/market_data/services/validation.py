from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from app.market_data.schemas.candle import NormalizedCandle
from app.market_data.services.normalization import is_within_nse_session, to_ist

ValidationPolicy = Literal["strict_ohlc", "daily_options_eod"]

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
    conflicting_duplicate_count: int = 0
    missing_timestamp_count: int = 0
    invalid_ohlc_count: int = 0
    zero_volume_count: int = 0
    eod_settlement_only_count: int = 0
    out_of_session_count: int = 0
    out_of_range_count: int = 0
    missing_oi_count: int = 0
    missing_iv_count: int = 0
    missing_delta_count: int = 0
    missing_gamma_count: int = 0
    missing_theta_count: int = 0
    missing_vega_count: int = 0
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


def is_valid_eod_settlement_row(candle: NormalizedCandle) -> bool:
    """Allow NSE EOD zero-volume settlement rows where open=high=low=0 and close>=0."""
    return (
        candle.volume == 0
        and candle.open == 0
        and candle.high == 0
        and candle.low == 0
        and candle.close >= 0
    )


def validate_candles(
    candles: list[NormalizedCandle],
    reference_now: datetime | None = None,
    policy: ValidationPolicy = "strict_ohlc",
    requested_from: date | None = None,
    requested_to: date | None = None,
) -> ValidationSummary:
    """Run OHLC, session, date-range, duplicate, zero-volume, completeness, and gap checks."""
    now_utc = reference_now or datetime.now(timezone.utc)
    summary = ValidationSummary(total_records=len(candles))

    if not candles:
        summary.validation_status = "UNAVAILABLE"
        return summary

    seen_by_ts: dict[datetime, NormalizedCandle] = {}
    accepted: list[NormalizedCandle] = []

    for candle in candles:
        if candle.timestamp > now_utc + timedelta(minutes=5):
            summary.missing_timestamp_count += 1
            summary.rejected_records.append(
                {"timestamp": candle.timestamp.isoformat(), "reason": "future_timestamp"}
            )
            continue

        ist_dt = to_ist(candle.timestamp)
        if requested_from and ist_dt.date() < requested_from:
            summary.out_of_range_count += 1
            summary.rejected_records.append(
                {"timestamp": candle.timestamp.isoformat(), "reason": "before_requested_from"}
            )
            continue
        if requested_to and ist_dt.date() > requested_to:
            summary.out_of_range_count += 1
            summary.rejected_records.append(
                {"timestamp": candle.timestamp.isoformat(), "reason": "after_requested_to"}
            )
            continue

        if candle.timestamp in seen_by_ts:
            summary.duplicate_count += 1
            prev = seen_by_ts[candle.timestamp]
            if (
                prev.open != candle.open
                or prev.high != candle.high
                or prev.low != candle.low
                or prev.close != candle.close
                or prev.volume != candle.volume
            ):
                summary.conflicting_duplicate_count += 1
            continue
        seen_by_ts[candle.timestamp] = candle

        if not is_valid_ohlc(candle):
            if policy == "daily_options_eod" and is_valid_eod_settlement_row(candle):
                summary.eod_settlement_only_count += 1
            else:
                summary.invalid_ohlc_count += 1
                summary.rejected_records.append(
                    {"timestamp": candle.timestamp.isoformat(), "reason": "invalid_ohlc"}
                )
                continue

        if candle.timeframe in ("1m", "5m", "15m", "1h") and not is_within_nse_session(
            candle.timestamp
        ):
            summary.out_of_session_count += 1

        if candle.volume == 0:
            summary.zero_volume_count += 1

        if candle.open_interest is None:
            summary.missing_oi_count += 1
        if candle.implied_volatility is None:
            summary.missing_iv_count += 1
        if candle.delta is None:
            summary.missing_delta_count += 1
        if candle.gamma is None:
            summary.missing_gamma_count += 1
        if candle.theta is None:
            summary.missing_theta_count += 1
        if candle.vega is None:
            summary.missing_vega_count += 1
        if (
            candle.implied_volatility is None
            and candle.delta is None
            and candle.gamma is None
            and candle.theta is None
            and candle.vega is None
        ):
            summary.missing_greeks_count += 1

        if candle.open > 0 and (candle.high - candle.low) / candle.open > 0.5:
            summary.outlier_flags.append(
                {
                    "timestamp": candle.timestamp.isoformat(),
                    "flag": "extreme_intrabar_range",
                }
            )

        accepted.append(candle)

    accepted.sort(key=lambda c: c.timestamp)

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
    elif (
        summary.invalid_ohlc_count > 0
        or summary.duplicate_count > 0
        or summary.gap_count > 0
        or summary.out_of_range_count > 0
    ):
        summary.validation_status = "INCOMPLETE"
    else:
        summary.validation_status = "VALID"

    return summary
