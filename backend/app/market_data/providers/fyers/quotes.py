from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from app.market_data.providers.base import ProviderDataError
from app.market_data.schemas.market_quote import DepthLevel, NormalizedQuote


def _dec(val: Any) -> Decimal | None:
    if val is None or val == "":
        return None
    return Decimal(str(val))


def parse_quotes_response(payload: dict[str, Any], provider: str) -> list[NormalizedQuote]:
    raw_list = payload.get("d")
    if raw_list is None:
        raise ProviderDataError("FYERS quotes response missing 'd' array.")
    if not isinstance(raw_list, list):
        raise ProviderDataError("FYERS quotes 'd' field must be a list.")

    quotes: list[NormalizedQuote] = []
    for entry in raw_list:
        v = entry.get("v", {}) if isinstance(entry, dict) else {}
        symbol = entry.get("n") or v.get("symbol")
        ltp = _dec(v.get("lp"))
        if not symbol or ltp is None:
            raise ProviderDataError(f"Malformed quote entry: {entry}")
        ts_raw = v.get("tt")
        q_ts = (
            datetime.fromtimestamp(int(ts_raw), tz=timezone.utc)
            if ts_raw is not None
            else None
        )
        quotes.append(
            NormalizedQuote(
                provider=provider,
                symbol=str(symbol),
                ltp=ltp,
                open=_dec(v.get("open_price")),
                high=_dec(v.get("high_price")),
                low=_dec(v.get("low_price")),
                close=_dec(v.get("prev_close_price")),
                volume=int(v["volume"]) if v.get("volume") is not None else None,
                open_interest=int(v["oi"]) if v.get("oi") is not None else None,
                best_bid=_dec(v.get("bid")),
                best_ask=_dec(v.get("ask")),
                quote_timestamp=q_ts,
            )
        )
    return quotes


def parse_market_depth_response(
    payload: dict[str, Any],
    provider: str,
    symbol: str,
) -> NormalizedQuote | None:
    data = payload.get("d", {})
    if not isinstance(data, dict):
        raise ProviderDataError("FYERS depth response missing 'd' object.")
    item = data.get(symbol)
    if item is None:
        return None

    bids = [
        DepthLevel(
            price=Decimal(str(lvl["price"])),
            quantity=int(lvl["volume"]),
            orders=int(lvl["ord"]) if lvl.get("ord") is not None else None,
        )
        for lvl in item.get("bids", [])
    ]
    asks = [
        DepthLevel(
            price=Decimal(str(lvl["price"])),
            quantity=int(lvl["volume"]),
            orders=int(lvl["ord"]) if lvl.get("ord") is not None else None,
        )
        for lvl in item.get("ask", [])
    ]
    ltp = _dec(item.get("ltp")) or Decimal("0")
    return NormalizedQuote(
        provider=provider,
        symbol=symbol,
        ltp=ltp,
        open=_dec(item.get("o")),
        high=_dec(item.get("h")),
        low=_dec(item.get("l")),
        close=_dec(item.get("c")),
        volume=int(item["v"]) if item.get("v") is not None else None,
        open_interest=int(item["oi"]) if item.get("oi") is not None else None,
        best_bid=bids[0].price if bids else None,
        best_ask=asks[0].price if asks else None,
        bid_qty=bids[0].quantity if bids else None,
        ask_qty=asks[0].quantity if asks else None,
        bids=bids,
        asks=asks,
    )


def parse_option_chain_response(
    payload: dict[str, Any],
    provider: str,
) -> list[dict[str, Any]]:
    data = payload.get("data", {})
    if not isinstance(data, dict) or "optionsChain" not in data:
        raise ProviderDataError("FYERS option-chain response missing 'data.optionsChain'.")
    chain = data["optionsChain"]
    if not isinstance(chain, list):
        raise ProviderDataError("FYERS 'optionsChain' must be a list.")
    return [{"provider": provider, **row} for row in chain if isinstance(row, dict)]
