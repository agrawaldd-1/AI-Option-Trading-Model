import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator


def fit_chronological_calibrator(fitted_model, x_cal: np.ndarray, y_cal: np.ndarray, method: str = "sigmoid"):
    """Calibrate an already-fitted model on a separate chronological calibration split."""
    cal = CalibratedClassifierCV(FrozenEstimator(fitted_model), method=method)
    cal.fit(x_cal, y_cal)
    return cal
