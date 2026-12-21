import numpy as np
import pandas as pd


SECTOR_KEYS = ("auto", "bank", "fmcg", "it", "metal")


def precompute_sector_participation_matrix(
    sector_closes: pd.DataFrame,
    nifty_closes: pd.Series,
) -> pd.DataFrame:
    """
    Precompute causal sector participation features across available NSE sector indices:
    NIFTY_AUTO, NIFTY_BANK, NIFTY_FMCG, NIFTY_IT, NIFTY_METAL.
    Never fabricates unavailable sectors or index weights.
    """
    if sector_closes.empty:
        return pd.DataFrame()

    df = sector_closes.sort_index().astype("float64")
    idx_s = pd.Series(df.index, index=df.index)
    same_1 = (idx_s - idx_s.shift(1)).dt.total_seconds() == 300
    same_3 = (idx_s - idx_s.shift(3)).dt.total_seconds() == 900
    same_6 = (idx_s - idx_s.shift(6)).dt.total_seconds() == 1800

    consec_3 = df.notna() & df.shift(1).notna() & df.shift(2).notna() & df.shift(3).notna()
    consec_6 = consec_3 & df.shift(4).notna() & df.shift(5).notna() & df.shift(6).notna()

    r5 = df.pct_change(1, fill_method=None).where(same_1, np.nan)
    r15 = df.pct_change(3, fill_method=None).where(consec_3.mul(same_3, axis=0), np.nan)
    r30 = df.pct_change(6, fill_method=None).where(consec_6.mul(same_6, axis=0), np.nan)

    nifty_al = nifty_closes.reindex(df.index).astype("float64")
    nr5 = nifty_al.pct_change(1, fill_method=None).where(same_1, np.nan)
    nr15 = nifty_al.pct_change(3, fill_method=None).where(same_3, np.nan)

    out = pd.DataFrame(index=df.index)
    for col in df.columns:
        slug = col.replace("NSE:NIFTY_", "").lower()
        out[f"sec_{slug}_ret_5m"] = r5[col]
        out[f"sec_{slug}_ret_15m"] = r15[col]
        out[f"sec_{slug}_ret_30m"] = r30[col]
        out[f"sec_{slug}_rel_ret_15m"] = r15[col] - nr15

    v5 = r5.notna().sum(axis=1).astype("float64")
    v15 = r15.notna().sum(axis=1).astype("float64")
    out["sec_cross_agreement_5m"] = np.where(v5 > 0, np.sign(r5.fillna(0.0)).sum(axis=1) / v5, np.nan)
    out["sec_cross_agreement_15m"] = np.where(v15 > 0, np.sign(r15.fillna(0.0)).sum(axis=1) / v15, np.nan)
    out["sec_strength_dispersion_15m"] = r15.std(axis=1, ddof=0)
    out["sec_leader_ret_15m"] = r15.max(axis=1)
    out["sec_laggard_ret_15m"] = r15.min(axis=1)
    out["sec_leader_laggard_spread_15m"] = out["sec_leader_ret_15m"] - out["sec_laggard_ret_15m"]

    mean_sec_15m = r15.mean(axis=1)
    out["sec_momentum_accel"] = (mean_sec_15m - mean_sec_15m.shift(3)).where(same_3, np.nan)
    out["sec_divergence_vs_nifty"] = mean_sec_15m - nr15
    return out
