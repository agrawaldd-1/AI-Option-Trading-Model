import numpy as np
import pandas as pd

from app.services.indicators.base import ema_series


def precompute_universe_breadth_matrix(
    stock_closes: pd.DataFrame,
    nifty_closes: pd.Series,
    total_universe_count: int = 57,
) -> pd.DataFrame:
    """
    Precompute causal available-stock-universe breadth aligned to stock_closes index (5m).
    Never treats missing or stale stocks as unchanged or declining.
    """
    if stock_closes.empty:
        return pd.DataFrame()

    df = stock_closes.sort_index().astype("float64")
    # Same-session consecutive 5m, 15m (3 bars), 30m (6 bars) returns with intermediate candle checks
    idx_s = pd.Series(df.index, index=df.index)
    same_1 = (idx_s - idx_s.shift(1)).dt.total_seconds() == 300
    same_3 = (idx_s - idx_s.shift(3)).dt.total_seconds() == 900
    same_6 = (idx_s - idx_s.shift(6)).dt.total_seconds() == 1800

    consec_3 = df.notna() & df.shift(1).notna() & df.shift(2).notna() & df.shift(3).notna()
    consec_6 = consec_3 & df.shift(4).notna() & df.shift(5).notna() & df.shift(6).notna()

    ret_5m = df.pct_change(1, fill_method=None).where(same_1, np.nan)
    ret_15m = df.pct_change(3, fill_method=None).where(consec_3.mul(same_3, axis=0), np.nan)
    ret_30m = df.pct_change(6, fill_method=None).where(consec_6.mul(same_6, axis=0), np.nan)

    valid_5m = ret_5m.notna()
    active_5m = valid_5m.sum(axis=1).astype("float64")
    adv = (ret_5m > 0).sum(axis=1).astype("float64")
    dec = (ret_5m < 0).sum(axis=1).astype("float64")
    unch = ((ret_5m == 0) & valid_5m).sum(axis=1).astype("float64")

    net_ad_pct = np.where(active_5m > 0, (adv - dec) / active_5m, np.nan)
    net_ad_s = pd.Series(net_ad_pct, index=df.index)
    breadth_mom_3 = (net_ad_s - net_ad_s.shift(3)).where(same_3, np.nan)

    ema20 = df.apply(lambda s: ema_series(s.dropna(), 20).reindex(df.index))
    ema50 = df.apply(lambda s: ema_series(s.dropna(), 50).reindex(df.index))
    v_e20 = (df.notna() & ema20.notna()).sum(axis=1).astype("float64")
    v_e50 = (df.notna() & ema50.notna()).sum(axis=1).astype("float64")

    pct_e20 = np.where(v_e20 > 0, ((df > ema20) & ema20.notna()).sum(axis=1) / v_e20, np.nan)
    pct_e50 = np.where(v_e50 > 0, ((df > ema50) & ema50.notna()).sum(axis=1) / v_e50, np.nan)

    v15 = ret_15m.notna().sum(axis=1).astype("float64")
    v30 = ret_30m.notna().sum(axis=1).astype("float64")
    pct_pos_5m = np.where(active_5m > 0, adv / active_5m, np.nan)
    pct_pos_15m = np.where(v15 > 0, (ret_15m > 0).sum(axis=1) / v15, np.nan)
    pct_pos_30m = np.where(v30 > 0, (ret_30m > 0).sum(axis=1) / v30, np.nan)

    nifty_aligned = nifty_closes.reindex(df.index).astype("float64")
    n_ret_5m = nifty_aligned.pct_change(1, fill_method=None).where(same_1, np.nan)
    n_ret_15m = nifty_aligned.pct_change(3, fill_method=None).where(same_3, np.nan)

    n_sign_5m = np.sign(n_ret_5m.to_numpy())[:, None]
    stock_sign_5m = np.sign(ret_5m.to_numpy())
    confirm_cnt = np.where(
        valid_5m.to_numpy() & (n_sign_5m != 0) & (stock_sign_5m == n_sign_5m),
        1.0,
        0.0,
    ).sum(axis=1)
    confirm_pct = np.where((active_5m > 0) & (n_ret_5m.notna()), confirm_cnt / active_5m, np.nan)
    div_score = np.where(
        n_ret_15m.notna() & np.isfinite(pct_pos_15m),
        np.sign(n_ret_15m.to_numpy()) - ((pct_pos_15m - 0.5) * 2.0),
        np.nan,
    )

    out = pd.DataFrame(index=df.index)
    out["breadth_advance_count"] = np.where(active_5m > 0, adv, np.nan)
    out["breadth_decline_count"] = np.where(active_5m > 0, dec, np.nan)
    out["breadth_unchanged_count"] = np.where(active_5m > 0, unch, np.nan)
    out["breadth_ad_ratio"] = np.where(active_5m > 0, (adv + 1.0) / (dec + 1.0), np.nan)
    out["breadth_momentum_3"] = breadth_mom_3
    out["breadth_pct_above_ema20"] = pct_e20
    out["breadth_pct_above_ema50"] = pct_e50
    out["breadth_pct_pos_5m"] = pct_pos_5m
    out["breadth_pct_pos_15m"] = pct_pos_15m
    out["breadth_pct_pos_30m"] = pct_pos_30m
    out["breadth_confirming_nifty_pct"] = confirm_pct
    out["breadth_divergence_score"] = div_score
    out["breadth_valid_coverage_ratio"] = active_5m / float(max(1, total_universe_count))
    return out
