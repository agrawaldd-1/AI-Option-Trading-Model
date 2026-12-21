import numpy as np
import pandas as pd
from sklearn.feature_selection import VarianceThreshold
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

LABEL_TO_INT = {"DOWN": 0, "SIDEWAYS": 1, "UP": 2}
INT_TO_LABEL = {0: "DOWN", 1: "SIDEWAYS", 2: "UP"}


def build_training_preprocessor() -> Pipeline:
    """Fit ONLY on training fold; imputes missing values, drops zero-variance train columns, and scales."""
    return Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("var_thresh", VarianceThreshold(threshold=0.0)),
        ("scaler", StandardScaler()),
    ])


def get_transformed_feature_names(preprocessor: Pipeline, input_feature_names: list[str]) -> list[str]:
    vt = preprocessor.named_steps.get("var_thresh")
    if vt is None or not hasattr(vt, "get_support"):
        return list(input_feature_names)
    mask = vt.get_support()
    return [name for name, keep in zip(input_feature_names, mask) if keep]


def prepare_xy(
    df: pd.DataFrame,
    feature_cols: list[str],
    label_col: str = "movement_label",
) -> tuple[np.ndarray, np.ndarray]:
    x = df[feature_cols].to_numpy(dtype=np.float64)
    y = df[label_col].map(LABEL_TO_INT).to_numpy(dtype=np.int64)
    return x, y
