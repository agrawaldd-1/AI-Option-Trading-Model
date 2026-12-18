from typing import Any

DEFAULT_TREND_CONFIG: dict[str, Any] = {
    "ema_periods": [5, 10, 13, 21, 34, 45],
    "sma_periods": [20, 50, 200],
    "supertrend_atr_period": 10,
    "supertrend_multiplier": 3.0,
    "adx_period": 14,
    "slope_lookback": 3,
}

DEFAULT_MOMENTUM_CONFIG: dict[str, Any] = {
    "rsi_period": 14,
    "rsi_overbought": 70.0,
    "rsi_oversold": 30.0,
    "macd_fast": 12,
    "macd_slow": 26,
    "macd_signal": 9,
    "stoch_rsi_period": 14,
    "stoch_k_period": 14,
    "stoch_d_smooth": 3,
    "stoch_k_smooth": 3,
    "roc_periods": [5, 10, 20],
    "momentum_period": 10,
    "williams_r_period": 14,
    "cci_period": 20,
}

DEFAULT_VOLATILITY_CONFIG: dict[str, Any] = {
    "atr_period": 14,
    "bb_period": 20,
    "bb_std": 2.0,
    "keltner_ema_period": 20,
    "keltner_atr_period": 20,
    "keltner_multiplier": 2.0,
    "std_periods": [10, 20, 50],
    "hv_periods": [10, 20, 30],
}

DEFAULT_VOLUME_CONFIG: dict[str, Any] = {
    "volume_sma_periods": [10, 20, 50],
    "mfi_period": 14,
    "volume_roc_period": 10,
    "volume_zscore_period": 20,
    "volume_spike_zscore": 2.0,
}

DEFAULT_STRUCTURE_CONFIG: dict[str, Any] = {
    "swing_left": 2,
    "swing_right": 2,
    "rolling_high_low_period": 20,
    "opening_range_minutes": 15,
}
