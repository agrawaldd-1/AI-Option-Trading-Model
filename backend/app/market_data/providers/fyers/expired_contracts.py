from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from app.market_data.providers.base import ProviderDataError
from app.market_data.schemas.instrument import NormalizedInstrument


def parse_expiry_dates_response(payload: dict[str, Any]) -> list[date]:
    """Parse FYERS expiry-date discovery payload into sorted unique dates."""
    raw = payload.get("expiries")
    if raw is None and isinstance(payload.get("data"), dict):
        raw = payload["data"].get("expiries")
    if raw is None:
        raise ProviderDataError("FYERS expiry response missing 'expiries' field.")
    if not isinstance(raw, list):
        raise ProviderDataError("FYERS 'expiries' field must be a list.")

    dates: list[date] = []
    for item in raw:
        val = item.get("date") if isinstance(item, dict) else item
        try:
            dates.append(date.fromisoformat(str(val)))
        except ValueError as exc:
            raise ProviderDataError(f"Invalid expiry date format: {val}") from exc
    return sorted(set(dates))


def parse_expired_contracts_response(
    payload: dict[str, Any],
    provider: str,
    underlying: str,
    expiry_date: date,
) -> list[NormalizedInstrument]:
    """Parse FYERS expired option-contract discovery payload."""
    raw = payload.get("contracts")
    if raw is None and isinstance(payload.get("data"), dict):
        raw = payload["data"].get("contracts")
    if raw is None:
        raise ProviderDataError("FYERS contracts response missing 'contracts' field.")
    if not isinstance(raw, list):
        raise ProviderDataError("FYERS 'contracts' field must be a list.")

    now_utc = datetime.now(timezone.utc)
    instruments: list[NormalizedInstrument] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ProviderDataError("Each contract entry must be a JSON object.")

        symbol = item.get("symbol") or item.get("fyToken")
        option_type = (item.get("option_type") or item.get("opt_type") or "").upper()
        if not symbol or option_type not in ("CE", "PE"):
            raise ProviderDataError(f"Invalid option contract entry: {item}")

        strike_raw = item.get("strike_price") or item.get("strike")
        if strike_raw is None:
            raise ProviderDataError(f"Missing strike price in contract: {item}")

        lot_raw = item.get("lot_size")
        tick_raw = item.get("tick_size")

        instruments.append(
            NormalizedInstrument(
                provider=provider,
                provider_instrument_id=str(item.get("id") or item.get("fyToken") or symbol),
                exchange=str(item.get("exchange") or "NSE"),
                underlying=underlying,
                symbol=str(symbol),
                instrument_type="OPTION",
                option_type=option_type,  # type: ignore[arg-type]
                strike_price=Decimal(str(strike_raw)),
                expiry_date=date.fromisoformat(str(item.get("expiry") or expiry_date)),
                lot_size=int(lot_raw) if lot_raw is not None else None,
                tick_size=Decimal(str(tick_raw)) if tick_raw is not None else None,
                metadata_source="fyers_expired_contracts",
                last_updated=now_utc,
            )
        )
    return instruments
