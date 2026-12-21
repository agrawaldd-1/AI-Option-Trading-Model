import numpy as np


class MulticlassToBinaryMoveWrapper:
    """
    Importable wrapper converting a fitted 3-class [DOWN, SIDEWAYS, UP] pipeline
    into binary [NO_MOVE, MOVE] probabilities for portable calibration & inference.
    """

    def __init__(self, multiclass_pipe) -> None:
        self.multiclass_pipe = multiclass_pipe
        self.classes_ = np.array([0, 1])

    def fit(self, X, y=None):  # noqa: ARG002
        return self

    def predict_proba(self, X) -> np.ndarray:
        p = np.asarray(self.multiclass_pipe.predict_proba(X), dtype=float)
        p_move = np.clip(p[:, 0] + p[:, 2], 0.0, 1.0)
        return np.column_stack([1.0 - p_move, p_move])
