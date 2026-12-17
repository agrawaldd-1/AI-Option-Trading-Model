from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from app.market_data.providers.base import ProviderDataError
from app.market_data.schemas.candle import NormalizedCandle, SupportedTimeframe

TIMEFRAME_MAP: dict[SupportedTimeframe, str] = {
    "1m": "1",
    "5m": "5",
    "15m": "15",
    "1h": "60",
    "1d": "D",
}


def _to_decimal(val: Any) -> Decimal | None:
    if val is None or val == "":
        return None
    try:
        return Decimal(str(val))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ProviderDataError(f"Invalid numeric value in candle: {val}") from exc


def _to_utc_datetime(ts_val: Any) -> datetime:
    if isinstance(ts_val, (int, float)):
        return datetime.fromtimestamp(ts_val, tz=timezone.utc)
    if isinstance(ts_val, str):
        dt = datetime.fromisoformat(ts_val)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    raise ProviderDataError(f"Invalid timestamp in candle: {ts_val}")


def parse_historical_candles_response(
    payload: dict[str, Any],
    provider: str,
    symbol: str,
    timeframe: SupportedTimeframe,
) -> list[NormalizedCandle]:
    """Parse FYERS historical candle list or object rows into NormalizedCandle objects."""
    if payload.get("s") == "no_data":
        return []

    raw_candles = payload.get("candles")
    if raw_candles is None:
        raw_candles = payload.get("data", {}).get("candles") if isinstance(payload.get("data"), dict) else None

    if raw_candles is None:
        raise ProviderDataError("FYERS historical response missing 'candles' field.")

    if not isinstance(raw_candles, list):
        raise ProviderDataError("FYERS 'candles' field must be a list.")

    normalized: list[NormalizedCandle] = []
    for row in raw_candles:
        if isinstance(row, list):
            if len(row) < 6:
                raise ProviderDataError(f"FYERS candle row has fewer than 6 fields: {row}")
            ts = _to_utc_datetime(row[0])
            open_p = _to_decimal(row[1])
            high_p = _to_decimal(row[2])
            low_p = _to_decimal(row[3])
            close_p = _to_decimal(row[4])
            vol = int(row[5]) if row[5] is not None else 0
            oi = int(row[6]) if len(row) > 6 and row[6] is not None else None
            iv = _to_decimal(row[7]) if len(row) > 7 else None
            delta = _to_decimal(row[8]) if len(row) > 8 else None
            gamma = _to_decimal(row[9]) if len(row) > 9 else None
            theta = _to_decimal(row[10]) if len(row) > 10 else None
            vega = _to_decimal(row[11]) if len(row) > 11 else None
        elif isinstance(row, dict):
            ts = _to_utc_datetime(row.get("timestamp") or row.get("t"))
            open_p = _to_decimal(row.get("open") if "open" in row else row.get("o"))
            high_p = _to_decimal(row.get("high") if "high" in row else row.get("h"))
            low_p = _to_decimal(row.get("low") if "low" in row else row.get("l"))
            close_p = _to_decimal(row.get("close") if "close" in row else row.get("c"))
            raw_vol = row.get("volume") if "volume" in row else row.get("v")
            vol = int(raw_vol) if raw_vol is not None else 0
            raw_oi = row.get("oi") if "oi" in row else row.get("open_interest")
            oi = int(raw_oi) if raw_oi is not None else None
            iv = _to_decimal(row.get("iv") if "iv" in row else row.get("implied_volatility"))
            delta = _to_decimal(row.get("delta"))
            gamma = _to_decimal(row.get("gamma"))
            theta = _to_decimal(row.get("theta"))
            vega = _to_decimal(row.get("vega"))
        else:
            raise ProviderDataError(f"Unsupported candle row type: {type(row).__name__}")

        if open_p is None or high_p is None or low_p is None or close_p is None:
            raise ProviderDataError("Candle row missing required OHLC values.")

        normalized.append(
            NormalizedCandle(
                provider=provider,
                symbol=symbol,
                timeframe=timeframe,
                timestamp=ts,
                open=open_p,
                high=high_p,
                low=low_p,
                close=close_p,
                volume=vol,
                open_interest=oi,
                implied_volatility=iv,
                delta=delta,
                gamma=gamma,
                theta=theta,
                vega=vega,
            )
        )

    return normalized
