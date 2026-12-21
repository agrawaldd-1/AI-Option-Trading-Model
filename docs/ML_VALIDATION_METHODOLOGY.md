# ML Validation Methodology

- **Walk-Forward Validation:** Expanding-window chronological session folds (`n_folds=4`, `min_train_sessions=120`, `embargo_bars=6`) with label-window purging.
- **Metrics:** Balanced Accuracy, Macro F1, Weighted F1, per-class Precision/Recall/F1, Confusion Matrix, Log Loss, and Multiclass Brier Score.
- **Acceptance Criteria (`configs/ml.yaml`):** Must outperform Majority baseline on Macro F1 and Log Loss, achieve `min_balanced_accuracy >= 0.34`, and satisfy calibrated probability checks (`sum == 1.0 ± 1e-4`, `ECE <= 0.08`).
