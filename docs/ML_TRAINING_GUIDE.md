# ML Training Guide (Phase 11B — Google Colab)

1. Upload `data/ml_exports/dataset_v1.0.0/` and `training/` to Google Drive (`/content/drive/MyDrive/nifty_options_ai/`).
2. Open `notebooks/01_dataset_validation.ipynb` through `09_model_comparison_and_export.ipynb` in sequence.
3. Fit preprocessing (`SimpleImputer(strategy="median")` + `StandardScaler()`) **only** on `train.parquet` / training folds.
4. Train baselines (`Majority`, `Trend`, `Logistic Regression`) and tree ensembles (`Random Forest`, `Gradient Boosting`, `XGBoost`, `LightGBM`).
5. Calibrate probabilities on `calibration.parquet` (`sigmoid` / `isotonic`) and evaluate once on untouched `test.parquet`.
