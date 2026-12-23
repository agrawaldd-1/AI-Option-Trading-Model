from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.market_data.schemas.instrument import NormalizedInstrument
from app.services.broker.fyers.quotes import parse_option_chain_response
from app.services.broker.fyers.symbol_master import upsert_instruments_from_provider


def _parse_expiry_date(val: Any) -> date | None:
    if val is None:
        return None
    if isinstance(val, date):
        return val
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def sync_option_chain_contracts(
    db: Session,
    *,
    provider: Any,
    underlying: str = "NSE:NIFTY50-INDEX",
    strike_count: int = 3,
) -> dict[str, Any]:
    """
    Fetch genuine option chain from FYERS /options-chain-v3, validate CE/PE/strike/expiry,
    upsert verified Instrument metadata (never fabricating lot size), and return
    subscribed option contract symbols + initial quotes.
    """
    res = provider.get_option_chain(underlying=underlying, strike_count=strike_count)
    raw_data = res.raw_payload.get("data", {}) if isinstance(res.raw_payload, dict) else {}
    expiry_list = raw_data.get("expiryData", [])
    default_expiry = _parse_expiry_date(expiry_list[0].get("date")) if expiry_list and isinstance(expiry_list[0], dict) else None

    normalized: list[NormalizedInstrument] = []
    contracts: list[dict[str, Any]] = []
    now_utc = datetime.now(timezone.utc)

    for row in res.items:
        opt_type = str(row.get("option_type") or "").upper()
        sym = row.get("symbol")
        strike = row.get("strike_price")
        if not sym or opt_type not in ("CE", "PE") or strike is None:
            continue
        exp_d = _parse_expiry_date(row.get("expiry")) or default_expiry
        if exp_d is None:
            continue
        lot_raw = row.get("lot_size")
        normalized.append(
            NormalizedInstrument(
                provider="fyers",
                provider_instrument_id=str(row.get("fyToken") or sym),
                exchange="NSE",
                underlying="NIFTY",
                symbol=str(sym),
                instrument_type="OPTION",
                option_type=opt_type,  # type: ignore[arg-type]
                strike_price=Decimal(str(strike)),
                expiry_date=exp_d,
                lot_size=int(lot_raw) if lot_raw is not None else None,
                tick_size=Decimal("0.05"),
                metadata_source="fyers_options_chain_v3",
                last_updated=now_utc,
            )
        )
        contracts.append(
            {
                "symbol": str(sym),
                "option_type": opt_type,
                "strike_price": float(strike),
                "expiry_date": exp_d.isoformat(),
                "ltp": row.get("ltp"),
                "bid": row.get("bid"),
                "ask": row.get("ask"),
                "oi": row.get("oi"),
                "volume": row.get("volume"),
            }
        )

    upsert_res = upsert_instruments_from_provider(db, normalized)
    return {
        "underlying": underlying,
        "contracts_count": len(contracts),
        "symbols": [c["symbol"] for c in contracts],
        "contracts": contracts,
        "instruments_synced": upsert_res,
    }


__all__ = ["parse_option_chain_response", "sync_option_chain_contracts"]
