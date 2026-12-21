import numpy as np


def soft_vote_probabilities(prob_list: list[np.ndarray], weights: list[float] | None = None) -> np.ndarray:
    if not prob_list:
        raise ValueError("prob_list cannot be empty")
    w = np.array(weights if weights else [1.0] * len(prob_list), dtype=np.float64)
    w = w / w.sum()
    out = np.zeros_like(prob_list[0], dtype=np.float64)
    for p, wi in zip(prob_list, w):
        out += wi * p
    return out
