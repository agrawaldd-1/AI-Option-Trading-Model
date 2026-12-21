from app.services.ml.schemas import MLFeatureDefinitionSpec


def build_feature_registry(
    *,
    include_derivatives: bool = False,
    schema_version: str = "1.0.1",
) -> list[MLFeatureDefinitionSpec]:
    """Return the complete versioned ML feature registry with provenance, warm-up, and missing policies."""
    specs: list[MLFeatureDefinitionSpec] = []

    def _add(
        names: list[str],
        module: str,
        tf: str,
        rule: str,
        avail: str,
        warmup: int,
        missing: str,
        req: bool,
        dtype: str = "float64",
    ) -> None:
        for n in names:
            specs.append(
                MLFeatureDefinitionSpec(
                    feature_name=n,
                    dtype=dtype,
                    source_module=module,
                    timeframe=tf,
                    calculation_rule=rule,
                    availability_rule=avail,
                    warmup_bars=warmup,
                    missing_policy=missing,
                    required=req,
                    schema_version=schema_version,
                )
            )

    _add(
        ["ret_1_5m", "ret_3_5m", "ret_6_5m", "ret_12_5m", "log_ret_1_5m"],
        "ml.features.price", "5m", "Same-session 5m OHLC returns (absent at session open)", "candle_close_time <= t", 0, "PRESERVE_FLAG", False,
    )
    _add(
        [
            "candle_range_pct", "candle_body_pct", "upper_wick_pct", "lower_wick_pct",
            "dist_session_open_pct", "dist_session_high_pct", "dist_session_low_pct", "opening_gap_pct",
        ],
        "ml.features.price", "5m", "Completed 5m OHLC geometry & session distance", "candle_close_time <= t", 1, "REJECT_SAMPLE", True,
    )
    _add(
        [
            "dist_ema_5_pct", "dist_ema_21_pct", "dist_sma_50_pct", "dist_sma_200_pct",
            "ema_ribbon_alignment_num", "ema_ribbon_spread", "adx_14", "plus_di_14", "minus_di_14",
            "supertrend_direction", "htf_15m_ema_ribbon", "htf_15m_supertrend", "htf_15m_rsi_14", "htf_15m_adx_14",
            "htf_1h_ema_ribbon", "htf_1h_supertrend",
            "htf_1d_ema_ribbon", "htf_1d_supertrend", "htf_alignment_score",
        ],
        "ml.features.technical", "5m/15m/1h/1d", "Phase 4 v1.0.1 trend indicators", "available_at <= t", 200, "REJECT_SAMPLE", True,
    )
    _add(
        ["rsi_14", "rsi_slope", "macd_hist", "stoch_rsi_k", "roc_5", "roc_20", "cci_20", "williams_r_14"],
        "ml.features.technical", "5m", "Phase 4 v1.0.1 momentum indicators", "available_at <= t", 20, "REJECT_SAMPLE", True,
    )
    _add(
        [
            "dist_pdh_pct", "dist_pdl_pct", "dist_pdc_pct", "dist_pivot_pct", "cpr_width_pct",
            "dist_orh_15_pct", "dist_orl_15_pct", "dist_pwh_pct", "dist_pwl_pct",
            "dist_nearest_res_pct", "dist_nearest_sup_pct",
        ],
        "ml.features.technical", "5m", "Normalized distance to Phase 4 price levels", "available_at <= t", 20, "PRESERVE_FLAG", False,
    )
    _add(
        ["atr_pct_5m", "bb_bandwidth_5m", "bb_pct_b_5m", "kc_position_5m", "hv_20_5m"],
        "ml.features.volatility", "5m", "Phase 4 & 9.1 realized volatility indicators", "available_at <= t", 20, "REJECT_SAMPLE", True,
    )
    _add(
        ["vix_close", "vix_intraday_change_pct", "rv_5m", "rv_1h", "rv_1d", "vol_regime_num"],
        "ml.features.volatility", "5m/1h/1d", "Phase 9.1 v1.0.1 VIX & regime context", "as_of <= t", 20, "PRESERVE_FLAG", False,
    )
    _add(
        ["cand_bull_count", "cand_bear_count", "cand_neutral_count", "cand_net_score", "cand_bars_since_confirm"],
        "ml.features.patterns", "5m/15m", "Phase 5 v1.0.0 confirmed candlestick pattern summary", "confirmed_at <= t", 0, "PRESERVE_FLAG", False,
    )
    _add(
        ["cp_bull_count", "cp_bear_count", "cp_retest_confirmed_count", "cp_max_geometry_score", "cp_nearest_invalidation_pct", "cp_age_minutes"],
        "ml.features.patterns", "15m/1h", "Phase 7.1 v1.0.1 confirmed chart pattern summary", "confirmed_at <= t", 0, "PRESERVE_FLAG", False,
    )
    _add(
        [
            "struct_5m_num", "struct_15m_num", "struct_1h_num", "struct_1d_num",
            "dist_last_swing_high_pct", "dist_last_swing_low_pct", "premium_discount_num",
            "active_bos_bull", "active_bos_bear", "active_choch_bull", "active_choch_bear",
        ],
        "ml.features.structure", "5m/15m/1h/1d", "Phase 6.1 v1.0.1 causal market structure", "available_at <= t", 5, "PRESERVE_FLAG", False,
    )
    _add(
        [
            "setup_orb_dir", "setup_pdhl_dir", "setup_retest_dir", "setup_pullback_dir",
            "setup_false_bo_dir", "setup_gap_dir", "setup_cpr_pivot_dir", "setup_range_bo_dir",
            "setup_active_count", "vwap_available_flag",
        ],
        "ml.features.setups", "15m", "Phase 6.1 v1.0.1 confirmed intraday setups (VWAP unavailable for spot)", "available_at <= t", 0, "PRESERVE_FLAG", False,
    )
    _add(
        ["minutes_since_open", "minutes_until_close", "day_of_week", "session_progress", "is_expiry_day"],
        "ml.features.session", "5m", "IST trading session calendar context", "candle_close_time <= t", 0, "REJECT_SAMPLE", True,
    )

    if include_derivatives:
        _add(
            [
                "deriv_pcr_oi", "deriv_pcr_volume", "deriv_pcr_oi_change", "deriv_atm_iv",
                "deriv_expected_move_pct", "deriv_max_pain_dist_pct", "deriv_days_to_expiry",
                "deriv_age_trading_sessions", "deriv_available_flag",
            ],
            "ml.features.derivatives", "1d_eod", "Phase 8.1 v1.0.1 lagged EOD derivatives (assumed 18:00 IST)", "available_at <= t", 0, "REJECT_SAMPLE", True,
        )

    return specs
