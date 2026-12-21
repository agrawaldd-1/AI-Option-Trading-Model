# ML Training Guide (Phase 11B — Google Colab)

1. Upload `data/ml_exports/dataset_v1.0.1/` (specifically `15m/spot_df55895b` for the initial baseline) and `training/` to Google Drive (`/content/drive/MyDrive/nifty_options_ai/`).
2. Open `notebooks/nifty_options_ai_phase11_colab_training.ipynb` in Google Colab and run all sections in order.
3. Fit preprocessing (`SimpleImputer(strategy="median")` + `StandardScaler()`) **only** on `train.parquet` / training folds.
4. Train baselines (`Majority`, `Trend`, `Logistic Regression`) and tree ensembles (`Random Forest`, `Gradient Boosting`, `XGBoost`, `LightGBM`).
5. Calibrate probabilities on `calibration.parquet` (`sigmoid` / `isotonic`) and evaluate once on untouched `test.parquet`.
