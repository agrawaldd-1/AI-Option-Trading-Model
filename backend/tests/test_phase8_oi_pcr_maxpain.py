from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.services.options.chain_builder import build_eod_contract
from app.services.options.configuration import load_options_analysis_config
from app.services.options.max_pain import compute_max_pain
from app.services.options.oi_analysis import compute_oi_metrics
from app.services.options.pcr import compute_pcr_metrics

UTC = ZoneInfo("UTC")


def _c(iid: int, strike: float, otype: str, close: float, vol: int, oi: int | None, prev_oi: int | None = None):
    cfg = load_options_analysis_config()
    return build_eod_contract(
        underlying="NIFTY", instrument_id=iid, provider_instrument_id=f"{strike}_{otype}",
        expiry=date(2025, 11, 27), strike=strike, option_type=otype,
        exchange_timestamp=datetime(2025, 11, 20, 10, 0, tzinfo=UTC), trading_date=date(2025, 11, 20),
        open_p=close, high_p=close, low_p=close, close_p=close, settlement_price=close,
        volume=vol, open_interest=oi, quality_status="VALID",
        tradability_status="TRADABLE" if vol > 0 else "NO_TRADES",
        data_source="nse_fo_eod_csv", config=cfg, previous_oi=prev_oi,
    )


def test_oi_change_preserves_missing_previous_and_skips_zero_volume_buildup() -> None:
    cfg = load_options_analysis_config()
    prev = _c(1, 24000, "CE", 100.0, 5000, 100000)
    curr_traded = _c(1, 24000, "CE", 110.0, 8000, 120000, prev_oi=100000)
    curr_missing_prev = _c(2, 24100, "CE", 80.0, 0, 50000, prev_oi=None)

    summary, metrics = compute_oi_metrics([curr_traded, curr_missing_prev], {1: prev}, cfg.oi_analysis)
    assert summary["total_call_oi"] == 170000
    assert metrics[0].abs_oi_change == 20000
    assert metrics[0].buildup == "LONG_BUILDUP_CANDIDATE"
    assert metrics[1].abs_oi_change is None
    assert metrics[1].buildup == "UNKNOWN"


def test_pcr_zero_denominator_and_max_pain_payout_minimization_and_ties() -> None:
    cfg = load_options_analysis_config()
    # Zero call OI/volume -> PCR must return None
    pe_only = [_c(10, 24000, "PE", 100.0, 1000, 50000)]
    pcr_zero = compute_pcr_metrics(pe_only, 24000.0, cfg.pcr)
    assert pcr_zero["pcr_oi"] is None and pcr_zero["pcr_volume"] is None

    # Symmetric OI around 24000 & 24100 -> tied Max Pain
    tied_chain = [
        _c(1, 24000, "CE", 150.0, 100, 1000),
        _c(2, 24000, "PE", 50.0, 100, 1000),
        _c(3, 24100, "CE", 50.0, 100, 1000),
        _c(4, 24100, "PE", 150.0, 100, 1000),
    ]
    mp = compute_max_pain(tied_chain, "PARTIAL", spot_price=24050.0)
    assert mp["status"] == "PARTIAL_CHAIN_ESTIMATE"
    assert mp["tied_strikes"] == [24000.0, 24100.0]
