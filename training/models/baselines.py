import numpy as np


def majority_class_baseline(y_train: np.ndarray, n_samples: int, n_classes: int = 3) -> np.ndarray:
    counts = np.bincount(y_train, minlength=n_classes)
    probs = counts / max(1, counts.sum())
    return np.tile(probs, (n_samples, 1))


def historical_trend_baseline(x_ret_12: np.ndarray, threshold: float = 0.0) -> np.ndarray:
    probs = np.zeros((len(x_ret_12), 3), dtype=np.float64)
    for i, r in enumerate(x_ret_12):
        if np.isnan(r) or abs(r) <= threshold:
            probs[i] = [0.2, 0.6, 0.2]
        elif r > threshold:
            probs[i] = [0.15, 0.25, 0.60]
        else:
            probs[i] = [0.60, 0.25, 0.15]
    return probs
