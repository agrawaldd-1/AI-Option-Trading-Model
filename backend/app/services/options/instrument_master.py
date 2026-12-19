from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class EffectiveInstrumentMetadata:
    instrument_id: int
    underlying: str
    exchange: str
    contract_identifier: str
    expiry: date
    strike: float
    option_type: str
    lot_size: int | None
    tick_size: float | None
    contract_listing_date: date | None
    effective_from: date | None
    effective_to: date | None
    metadata_source: str
    metadata_version: str
    is_verified: bool


def resolve_effective_metadata(
    instrument_id: int,
    underlying: str,
    exchange: str,
    contract_identifier: str,
    expiry: date,
    strike: float,
    option_type: str,
    as_of_date: date,
    history_records: list[EffectiveInstrumentMetadata] | None = None,
    fallback_lot_size: int | None = None,
    fallback_tick_size: float | None = None,
    metadata_source: str = "unverified",
) -> EffectiveInstrumentMetadata:
    """
    Resolve effective-dated contract metadata strictly for as_of_date.
    Never substitutes unverified current-day lot_size for historical contracts.
    """
    if history_records:
        matching = [
            rec
            for rec in history_records
            if (rec.effective_from is None or rec.effective_from <= as_of_date)
            and (rec.effective_to is None or as_of_date <= rec.effective_to)
            and rec.is_verified
        ]
        if matching:
            matching.sort(key=lambda r: (r.effective_from or date.min), reverse=True)
            return matching[0]

    # Only trust instrument-level metadata if explicitly verified (not unknown/unverified)
    verified = (
        fallback_lot_size is not None
        and fallback_lot_size > 0
        and metadata_source not in ("unverified", "nse_fo_eod_csv")
    )
    return EffectiveInstrumentMetadata(
        instrument_id=instrument_id,
        underlying=underlying,
        exchange=exchange,
        contract_identifier=contract_identifier,
        expiry=expiry,
        strike=strike,
        option_type=option_type,
        lot_size=fallback_lot_size if verified else None,
        tick_size=fallback_tick_size if verified else None,
        contract_listing_date=None,
        effective_from=None,
        effective_to=None,
        metadata_source=metadata_source,
        metadata_version="unverified" if not verified else "verified_v1",
        is_verified=verified,
    )
