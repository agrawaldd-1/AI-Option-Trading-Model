from typing import Any

from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression


def create_model(family: str, params: dict[str, Any] | None = None, seed: int = 42):
    p = dict(params or {})
    if family == "LOGISTIC_REGRESSION":
        return LogisticRegression(random_state=seed, **p)
    if family == "RANDOM_FOREST":
        return RandomForestClassifier(random_state=seed, n_jobs=-1, **p)
    if family == "GRADIENT_BOOSTING":
        return GradientBoostingClassifier(random_state=seed, **p)
    if family == "XGBOOST":
        from xgboost import XGBClassifier
        return XGBClassifier(random_state=seed, eval_metric="mlogloss", n_jobs=-1, **p)
    if family == "LIGHTGBM":
        from lightgbm import LGBMClassifier
        return LGBMClassifier(random_state=seed, n_jobs=-1, **p)
    raise ValueError(f"Unsupported model family: {family}")
