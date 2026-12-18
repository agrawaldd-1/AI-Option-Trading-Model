import numpy as np
import pandas as pd


REQUIRED_OHLC_COLUMNS = ("open", "high", "low", "close")


def validate_ohlcv_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Validate and normalize an input OHLCV DataFrame without fabricating or backfilling data."""
    if df.empty:
        return df.copy()

    missing_cols = [c for c in REQUIRED_OHLC_COLUMNS if c not in df.columns]
    if missing_cols:
        raise ValueError(f"Input DataFrame missing required columns: {missing_cols}")

    out = df.copy()
    for col in REQUIRED_OHLC_COLUMNS:
        out[col] = pd.to_numeric(out[col], errors="coerce").astype("float64")

    if "volume" in out.columns:
        out["volume"] = pd.to_numeric(out["volume"], errors="coerce").astype("float64")
    else:
        out["volume"] = np.nan

    if "timestamp" in out.columns:
        out = out.sort_values("timestamp").reset_index(drop=True)

    return out


def has_genuine_volume(df: pd.DataFrame) -> bool:
    """Return True only if at least one bar has strictly positive finite traded volume."""
    if "volume" not in df.columns or df.empty:
        return False
    vol = pd.to_numeric(df["volume"], errors="coerce")
    return bool((vol > 0).any())
