from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.main import app
from app.services.options.chain_builder import build_chain_snapshot, build_eod_contract
from app.services.options.configuration import load_contract_selection_config, load_options_analysis_config
from app.services.options.contract_selector import select_best_across_snapshots, select_option_contract
from app.services.options.engine import enrich_and_analyze_chain
from app.services.options.historical_access import get_point_in_time_eod_date
from app.services.options.liquidity import assess_contract_liquidity
from app.services.options.pcr import compute_pcr_metrics

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _pg_available() -> bool:
    if "postgresql" not in get_settings().DATABASE_URL:
        return False
    try:
        db = SessionLocal()
        db.execute(text("SELECT 1"))
        db.close()
        return True
    except Exception:
        return False


def test_zero_volume_settlement_ohlc_zero_preserved_for_oi_and_excluded_from_iv_and_selection() -> None:
    cfg = load_options_analysis_config()
    sel_cfg = load_contract_selection_config()
    t_date = date(2025, 11, 20)
    exp = date(2025, 11, 27)
    exch_ts = datetime(2025, 11, 20, 15, 30, tzinfo=IST).astimezone(UTC)
    dec_ts = datetime(2025, 11, 20, 18, 30, tzinfo=IST).astimezone(UTC)

    # Exact NSE EOD CSV format for zero-volume settlement rows: open=high=low=0, close=100, vol=0, oi=50000
    c_settle_ce = build_eod_contract(
        underlying="NIFTY", instrument_id=101, provider_instrument_id="24000_CE",
        expiry=exp, strike=24000.0, option_type="CE", exchange_timestamp=exch_ts, trading_date=t_date,
        open_p=0.0, high_p=0.0, low_p=0.0, close_p=100.0, settlement_price=100.0,
        volume=0, open_interest=50000, quality_status="VALID", tradability_status="NO_TRADES",
        data_source="nse_fo_eod_csv", config=cfg,
    )
    c_settle_pe = build_eod_contract(
        underlying="NIFTY", instrument_id=102, provider_instrument_id="24000_PE",
        expiry=exp, strike=24000.0, option_type="PE", exchange_timestamp=exch_ts, trading_date=t_date,
        open_p=0.0, high_p=0.0, low_p=0.0, close_p=120.0, settlement_price=120.0,
        volume=0, open_interest=75000, quality_status="VALID", tradability_status="NO_TRADES",
        data_source="nse_fo_eod_csv", config=cfg,
    )
    snap = build_chain_snapshot(
        contracts=[c_settle_ce, c_settle_pe],
        underlying="NIFTY", trading_date=t_date, expiry=exp, config=cfg, spot_price=24000.0,
    )
    assert snap.ce_count == 1 and snap.pe_count == 1
    assert snap.coverage_status == "PARTIAL"

    analyzed = enrich_and_analyze_chain(snap, cfg)
    assert analyzed["pcr"]["pcr_oi"] == 1.5
    assert analyzed["max_pain"]["max_pain_strike"] == 24000.0
    for c in analyzed["snapshot"].contracts:
        assert c.last_traded_price is None
        assert c.implied_volatility is None
        assert c.delta is None

    # Rejected from traded-premium contract selection
    sel = select_option_contract(analyzed["snapshot"], requested_option_type="CE", decision_timestamp=dec_ts, cfg=sel_cfg)
    assert sel.selection_status == "NO_ELIGIBLE_CONTRACT"


def test_conflicting_duplicates_both_rejected() -> None:
    cfg = load_options_analysis_config()
    t_date = date(2025, 11, 20)
    exp = date(2025, 11, 27)
    exch_ts = datetime(2025, 11, 20, 15, 30, tzinfo=IST).astimezone(UTC)
    c1 = build_eod_contract(
        underlying="NIFTY", instrument_id=1, provider_instrument_id="24000_CE",
        expiry=exp, strike=24000.0, option_type="CE", exchange_timestamp=exch_ts, trading_date=t_date,
        open_p=100, high_p=110, low_p=90, close_p=105, settlement_price=105.0,
        volume=1000, open_interest=50000, quality_status="VALID", tradability_status="TRADABLE",
        data_source="nse_fo_eod_csv", config=cfg,
    )
    c2_conflict = c1.model_copy(update={"open_interest": 99999})
    snap = build_chain_snapshot(contracts=[c1, c2_conflict], underlying="NIFTY", trading_date=t_date, expiry=exp, config=cfg)
    assert snap.ce_count == 0
    assert snap.coverage_status == "UNAVAILABLE"
    assert any("conflicting_duplicate_contract" in i for i in snap.validation_issues)


def test_expired_contract_rejected_at_decision_timestamp_and_multi_expiry_evaluated() -> None:
    opt_cfg = load_options_analysis_config()
    sel_cfg = load_contract_selection_config()
    t_date = date(2025, 11, 20)
    exp_old = date(2025, 11, 27)
    exp_next = date(2025, 12, 4)
    exch_ts = datetime(2025, 11, 20, 15, 30, tzinfo=IST).astimezone(UTC)
    # Decision on 28 Nov 2025: exp_old (27 Nov) is EXPIRED; exp_next (4 Dec) is eligible
    dec_ts = datetime(2025, 11, 28, 10, 0, tzinfo=IST).astimezone(UTC)

    c_old = build_eod_contract(
        underlying="NIFTY", instrument_id=10, provider_instrument_id="24000_CE_OLD",
        expiry=exp_old, strike=24000.0, option_type="CE", exchange_timestamp=exch_ts, trading_date=t_date,
        open_p=150, high_p=160, low_p=140, close_p=155, settlement_price=155.0,
        volume=50000, open_interest=200000, quality_status="VALID", tradability_status="TRADABLE",
        data_source="nse_fo_eod_csv", config=opt_cfg,
    ).model_copy(update={"delta": 0.45, "implied_volatility": 0.16, "theta": -8.0})

    c_next = c_old.model_copy(update={"instrument_id": 11, "provider_instrument_id": "24000_CE_NEXT", "expiry": exp_next})
    snap_old = build_chain_snapshot(contracts=[c_old], underlying="NIFTY", trading_date=t_date, expiry=exp_old, config=opt_cfg, spot_price=24000.0)
    snap_next = build_chain_snapshot(contracts=[c_next], underlying="NIFTY", trading_date=t_date, expiry=exp_next, config=opt_cfg, spot_price=24000.0)

    res_old = select_option_contract(snap_old, requested_option_type="CE", decision_timestamp=dec_ts, cfg=sel_cfg)
    assert res_old.selection_status == "NO_ELIGIBLE_CONTRACT"
    assert "CONTRACT_EXPIRED" in res_old.rejection_reasons

    res_multi = select_best_across_snapshots([snap_old, snap_next], requested_option_type="CE", decision_timestamp=dec_ts, cfg=sel_cfg)
    assert res_multi.selection_status == "RESEARCH_CANDIDATES_AVAILABLE"
    assert res_multi.selected_contract is not None
    assert res_multi.selected_contract.expiry == exp_next


def test_missing_near_atm_put_returns_none_and_missing_qty_rejected_in_live_mode() -> None:
    cfg = load_options_analysis_config()
    t_date = date(2025, 11, 20)
    exp = date(2025, 11, 27)
    exch_ts = datetime(2025, 11, 20, 15, 30, tzinfo=IST).astimezone(UTC)

    ce_atm = build_eod_contract(
        underlying="NIFTY", instrument_id=1, provider_instrument_id="24000_CE",
        expiry=exp, strike=24000.0, option_type="CE", exchange_timestamp=exch_ts, trading_date=t_date,
        open_p=150, high_p=160, low_p=140, close_p=155, settlement_price=155.0,
        volume=50000, open_interest=200000, quality_status="VALID", tradability_status="TRADABLE",
        data_source="nse_fo_eod_csv", config=cfg,
    )
    pcr = compute_pcr_metrics([ce_atm], spot_price=24000.0, cfg=cfg.pcr)
    assert pcr["near_atm_pcr_oi"] is None

    # Live quote without bid/ask quantities must NOT be marked executable
    live_no_qty = ce_atm.model_copy(update={"bid_price": 154.0, "ask_price": 156.0, "bid_quantity": None, "ask_quantity": None})
    liq = assess_contract_liquidity(live_no_qty, "LIVE_QUOTE_ANALYSIS", decision_timestamp=exch_ts)
    assert liq.has_live_executable_quote is False
    assert "MISSING_OR_NON_POSITIVE_EXECUTABLE_QUANTITY" in liq.issues


def test_unsupported_pricing_model_rejected() -> None:
    cfg = load_options_analysis_config()
    bad_cfg = cfg.model_copy(update={"pricing": cfg.pricing.model_copy(update={"model": "BLACK_76"})})
    snap = build_chain_snapshot(contracts=[], underlying="NIFTY", trading_date=date(2025, 11, 20), expiry=date(2025, 11, 27), config=cfg)
    with pytest.raises(ValueError, match="Unsupported pricing model"):
        enrich_and_analyze_chain(snap, bad_cfg)


@pytest.mark.skipif(not _pg_available(), reason="PostgreSQL database not available")
def test_staleness_limit_enforced_and_api_defaults_to_v101() -> None:
    db = SessionLocal()
    client = TestClient(app)
    try:
        cfg = load_options_analysis_config()
        assert cfg.version == "1.0.1"
        # Far-future decision timestamp in 2099 exceeds max_eod_lagged_sessions=3 -> returns None
        stale_ts = datetime(2099, 5, 1, 10, 0, tzinfo=IST).astimezone(UTC)
        t_date, _ = get_point_in_time_eod_date(db, "NIFTY", stale_ts, cfg, allow_lagged_context=True)
        assert t_date is None

        cov = client.get("/api/v1/options/coverage")
        assert cov.status_code == 200
        assert cov.json()["configuration_version"] == "1.0.1"
    finally:
        db.close()
