import numpy as np
import pandas as pd
from sklearn.feature_selection import VarianceThreshold
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

LABEL_TO_INT = {"DOWN": 0, "SIDEWAYS": 1, "UP": 2}
INT_TO_LABEL = {0: "DOWN", 1: "SIDEWAYS", 2: "UP"}


def build_training_preprocessor() -> Pipeline:
    """Fit ONLY on training fold; keeps empty features aligned so VarianceThreshold drops them cleanly."""
    return Pipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("var_thresh", VarianceThreshold(threshold=0.0)),
        ("scaler", StandardScaler()),
    ])


def get_transformed_feature_names(preprocessor: Pipeline, input_feature_names: list[str]) -> list[str]:
    names = list(input_feature_names)
    imp = preprocessor.named_steps.get("imputer")
    if imp is not None and hasattr(imp, "get_feature_names_out"):
        names = list(imp.get_feature_names_out(names))
    vt = preprocessor.named_steps.get("var_thresh")
    if vt is not None and hasattr(vt, "get_support"):
        mask = vt.get_support()
        names = [name for name, keep in zip(names, mask) if keep]
    return names


def prepare_xy(
    df: pd.DataFrame,
    feature_cols: list[str],
    label_col: str = "movement_label",
) -> tuple[np.ndarray, np.ndarray]:
    missing = [c for c in feature_cols if c not in df.columns]
    if missing:
        raise KeyError(f"Missing canonical feature column(s): {missing[:10]}")
    x = df[feature_cols].to_numpy(dtype=np.float64)
    y = df[label_col].map(LABEL_TO_INT).to_numpy(dtype=np.int64)
    return x, y
