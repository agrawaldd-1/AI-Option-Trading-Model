from typing import Any

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

LABEL_TO_INT = {"DOWN": 0, "SIDEWAYS": 1, "UP": 2}
INT_TO_LABEL = {0: "DOWN", 1: "SIDEWAYS", 2: "UP"}


def build_training_preprocessor() -> Pipeline:
    """Fit ONLY on training fold; never fit on validation/calibration/test."""
    return Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("scaler", StandardScaler()),
    ])


def prepare_xy(
    df: pd.DataFrame,
    feature_cols: list[str],
    label_col: str = "movement_label",
) -> tuple[np.ndarray, np.ndarray]:
    x = df[feature_cols].to_numpy(dtype=np.float64)
    y = df[label_col].map(LABEL_TO_INT).to_numpy(dtype=np.int64)
    return x, y
