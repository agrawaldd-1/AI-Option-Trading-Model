from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.services.options.chain_builder import build_chain_snapshot, build_eod_contract
from app.services.options.configuration import load_contract_selection_config, load_options_analysis_config
from app.services.options.contract_selector import select_option_contract
from app.services.options.liquidity import assess_contract_liquidity

UTC = ZoneInfo("UTC")


def test_liquidity_and_contract_selection_hard_gates() -> None:
    opt_cfg = load_options_analysis_config()
    sel_cfg = load_contract_selection_config()
    t_date = date(2025, 11, 20)
    exp = date(2025, 11, 27)
    exch_ts = datetime(2025, 11, 20, 10, 0, tzinfo=UTC)
    dec_ts = datetime(2025, 11, 20, 13, 0, tzinfo=UTC)  # 18:30 IST (after 18:00 EOD pub)

    c_ok = build_eod_contract(
        underlying="NIFTY", instrument_id=1, provider_instrument_id="24000_CE",
        expiry=exp, strike=24000.0, option_type="CE", exchange_timestamp=exch_ts, trading_date=t_date,
        open_p=150, high_p=160, low_p=140, close_p=155, settlement_price=155.0,
        volume=50000, open_interest=200000, quality_status="VALID", tradability_status="TRADABLE",
        data_source="nse_fo_eod_csv", config=opt_cfg,
    ).model_copy(update={"delta": 0.48, "implied_volatility": 0.16, "theta": -12.0})

    c_low_vol = c_ok.model_copy(update={"instrument_id": 2, "strike": 25000.0, "volume": 5, "delta": 0.05})
    snap = build_chain_snapshot(
        contracts=[c_ok, c_low_vol], underlying="NIFTY", trading_date=t_date, expiry=exp, config=opt_cfg, spot_price=24000.0
    )

    # Historical EOD mode can be RESEARCH_ELIGIBLE, never EXECUTION_ELIGIBLE or execution_authorized
    res = select_option_contract(snap, requested_option_type="CE", decision_timestamp=dec_ts, cfg=sel_cfg)
    assert res.selection_status == "RESEARCH_CANDIDATES_AVAILABLE"
    assert res.execution_authorized is False
    assert res.confidence_probability is None
    assert res.selected_contract is not None
    assert res.selected_contract.eligibility_status == "RESEARCH_ELIGIBLE"
    assert res.selected_contract.affordability_status == "UNKNOWN"

    # All rejected -> NO_ELIGIBLE_CONTRACT
    snap_bad = build_chain_snapshot(contracts=[c_low_vol], underlying="NIFTY", trading_date=t_date, expiry=exp, config=opt_cfg)
    res_none = select_option_contract(snap_bad, requested_option_type="CE", decision_timestamp=dec_ts, cfg=sel_cfg)
    assert res_none.selection_status == "NO_ELIGIBLE_CONTRACT"

    # Live quote validation rejects crossed bid-ask & stale quotes
    crossed = c_ok.model_copy(update={"bid_price": 160.0, "ask_price": 150.0, "exchange_timestamp": dec_ts - timedelta(seconds=60)})
    liq = assess_contract_liquidity(crossed, "LIVE_QUOTE_ANALYSIS", decision_timestamp=dec_ts, max_quote_age_seconds=15)
    assert not liq.has_live_executable_quote
