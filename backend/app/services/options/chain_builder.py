from datetime import date, datetime

from app.services.options.base import OperatingMode
from app.services.options.chain_validation import validate_and_deduplicate_chain
from app.services.options.configuration import OptionsAnalysisConfig
from app.services.options.expiry_calendar import compute_eod_available_at
from app.services.options.instrument_master import EffectiveInstrumentMetadata
from app.services.options.schemas import CanonicalOptionChainSnapshot, CanonicalOptionContract


def build_eod_contract(
    *,
    underlying: str,
    instrument_id: int,
    provider_instrument_id: str,
    expiry: date,
    strike: float,
    option_type: str,
    exchange_timestamp: datetime,
    trading_date: date,
    open_p: float,
    high_p: float,
    low_p: float,
    close_p: float,
    settlement_price: float | None,
    volume: int,
    open_interest: int | None,
    quality_status: str,
    tradability_status: str,
    data_source: str,
    config: OptionsAnalysisConfig,
    metadata: EffectiveInstrumentMetadata | None = None,
    dataset_version: str | None = None,
    previous_oi: int | None = None,
    is_lagged_context: bool = False,
) -> CanonicalOptionContract:
    """Construct a canonical EOD option contract, keeping traded premiums separate from settlement_price."""
    avail_at = compute_eod_available_at(
        trading_date,
        config.eod_publication.availability_ist_hour,
        config.eod_publication.availability_ist_minute,
    )
    snapshot_id = f"EOD:{underlying}:{trading_date.isoformat()}:{expiry.isoformat()}"
    is_traded = volume > 0 and tradability_status != "NO_TRADES"
    ltp = close_p if is_traded else None

    oi_change: int | None = None
    if open_interest is not None and previous_oi is not None:
        oi_change = open_interest - previous_oi

    return CanonicalOptionContract(
        underlying=underlying,
        instrument_id=instrument_id,
        provider_instrument_id=provider_instrument_id,
        expiry=expiry,
        strike=strike,
        option_type=option_type,  # type: ignore[arg-type]
        lot_size=metadata.lot_size if (metadata and metadata.is_verified) else None,
        tick_size=metadata.tick_size if (metadata and metadata.is_verified) else None,
        exchange_timestamp=exchange_timestamp,
        available_at=avail_at,
        snapshot_id=snapshot_id,
        last_traded_price=ltp,
        open=open_p,
        high=high_p,
        low=low_p,
        close=close_p,
        settlement_price=settlement_price,
        bid_price=None,
        ask_price=None,
        bid_quantity=None,
        ask_quantity=None,
        volume=volume,
        open_interest=open_interest,
        change_in_open_interest=oi_change,
        implied_volatility=None,
        delta=None,
        gamma=None,
        theta=None,
        vega=None,
        pricing_model=None,
        data_source=data_source,
        data_quality=quality_status,
        tradability_status=tradability_status,
        dataset_version=dataset_version,
        configuration_version=config.version,
        instrument_metadata_version=metadata.metadata_version if metadata else "unverified",
        source_type="HISTORICAL_EOD",
        derived_field_availability={
            "oi_change": oi_change is not None,
            "bid_ask": False,
            "intraday_quotes": False,
            "lot_size": bool(metadata and metadata.is_verified and metadata.lot_size is not None),
        },
        estimation_assumptions={
            "eod_publication": config.eod_publication.assumption_label,
        },
        is_lagged_context=is_lagged_context,
    )


def build_chain_snapshot(
    *,
    contracts: list[CanonicalOptionContract],
    underlying: str,
    trading_date: date,
    expiry: date,
    config: OptionsAnalysisConfig,
    operating_mode: OperatingMode = "HISTORICAL_EOD_RESEARCH",
    spot_price: float | None = None,
    spot_available_at: datetime | None = None,
    data_source: str = "nse_fo_eod_csv",
    dataset_version: str | None = None,
    is_lagged_context: bool = False,
) -> CanonicalOptionChainSnapshot:
    """Group, validate, and normalize an expiry-wise option chain snapshot."""
    valid_contracts, cov_status, issues = validate_and_deduplicate_chain(
        contracts, trading_date, config.chain_coverage
    )
    avail_at = compute_eod_available_at(
        trading_date,
        config.eod_publication.availability_ist_hour,
        config.eod_publication.availability_ist_minute,
    )
    exch_ts = max((c.exchange_timestamp for c in valid_contracts), default=avail_at)
    ce_cnt = sum(1 for c in valid_contracts if c.option_type == "CE")
    pe_cnt = sum(1 for c in valid_contracts if c.option_type == "PE")
    strike_cnt = len({round(c.strike, 4) for c in valid_contracts})
    snapshot_id = f"EOD:{underlying}:{trading_date.isoformat()}:{expiry.isoformat()}"

    return CanonicalOptionChainSnapshot(
        snapshot_id=snapshot_id,
        operating_mode=operating_mode,
        trading_date=trading_date,
        underlying=underlying,
        expiry=expiry,
        exchange_timestamp=exch_ts,
        available_at=avail_at,
        spot_price=spot_price,
        spot_available_at=spot_available_at,
        coverage_status=cov_status,
        ce_count=ce_cnt,
        pe_count=pe_cnt,
        strike_count=strike_cnt,
        data_source=data_source,
        dataset_version=dataset_version,
        configuration_version=config.version,
        is_lagged_context=is_lagged_context,
        contracts=sorted(valid_contracts, key=lambda c: (c.strike, c.option_type)),
        validation_issues=issues,
    )
