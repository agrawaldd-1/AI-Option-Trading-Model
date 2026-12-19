from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.services.options.chain_builder import build_chain_snapshot, build_eod_contract
from app.services.options.configuration import load_options_analysis_config
from app.services.options.instrument_master import EffectiveInstrumentMetadata, resolve_effective_metadata

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def test_chain_grouping_dedup_partial_and_zero_volume_settlement() -> None:
    cfg = load_options_analysis_config()
    t_date = date(2025, 11, 20)
    exp = date(2025, 11, 27)
    exch_ts = datetime(2025, 11, 20, 15, 30, tzinfo=IST).astimezone(UTC)

    c1 = build_eod_contract(
        underlying="NIFTY", instrument_id=1, provider_instrument_id="OPT_24000_CE",
        expiry=exp, strike=24000.0, option_type="CE", exchange_timestamp=exch_ts, trading_date=t_date,
        open_p=120, high_p=130, low_p=110, close_p=125, settlement_price=125.0,
        volume=0, open_interest=50000, quality_status="VALID", tradability_status="NO_TRADES",
        data_source="nse_fo_eod_csv", config=cfg,
    )
    # Zero-volume NO_TRADES must preserve settlement_price but keep last_traded_price=None
    assert c1.settlement_price == 125.0
    assert c1.last_traded_price is None

    # Duplicate contract rejected; missing PE side -> PARTIAL
    c_dup = c1.model_copy()
    c_bad_strike = c1.model_copy(update={"strike": -100.0, "provider_instrument_id": "BAD"})
    snap = build_chain_snapshot(
        contracts=[c1, c_dup, c_bad_strike],
        underlying="NIFTY", trading_date=t_date, expiry=exp, config=cfg,
    )
    assert snap.ce_count == 1
    assert snap.pe_count == 0
    assert snap.coverage_status == "PARTIAL"
    assert any("duplicate_contract" in i for i in snap.validation_issues)
    assert any("missing_option_side" in i for i in snap.validation_issues)


def test_effective_dated_instrument_master_and_unverified_lot_size() -> None:
    hist = [
        EffectiveInstrumentMetadata(1, "NIFTY", "NSE", "N24000CE", date(2025, 11, 27), 24000.0, "CE", 50, 0.05, None, date(2024, 1, 1), date(2024, 4, 25), "nse_circular", "v1", True),
        EffectiveInstrumentMetadata(1, "NIFTY", "NSE", "N24000CE", date(2025, 11, 27), 24000.0, "CE", 25, 0.05, None, date(2024, 4, 26), date(2024, 11, 19), "nse_circular", "v2", True),
        EffectiveInstrumentMetadata(1, "NIFTY", "NSE", "N24000CE", date(2025, 11, 27), 24000.0, "CE", 75, 0.05, None, date(2024, 11, 20), None, "nse_circular", "v3", True),
    ]
    m_old = resolve_effective_metadata(1, "NIFTY", "NSE", "N24000CE", date(2025, 11, 27), 24000.0, "CE", date(2024, 6, 1), hist)
    assert m_old.lot_size == 25 and m_old.is_verified

    m_new = resolve_effective_metadata(1, "NIFTY", "NSE", "N24000CE", date(2025, 11, 27), 24000.0, "CE", date(2025, 1, 15), hist)
    assert m_new.lot_size == 75 and m_new.is_verified

    # Unverified fallback must remain None
    m_unv = resolve_effective_metadata(2, "NIFTY", "NSE", "N24000PE", date(2025, 11, 27), 24000.0, "PE", date(2025, 1, 15), None, fallback_lot_size=75, metadata_source="nse_fo_eod_csv")
    assert m_unv.lot_size is None and not m_unv.is_verified
