# Google Colab Setup

- **Dependencies:** `training/requirements.txt` (`numpy`, `pandas`, `pyarrow`, `scikit-learn`, `xgboost`, `lightgbm`, `joblib`, `matplotlib`, `seaborn`, `optuna`, `shap`).
- **Checksum Verification:** Run `01_dataset_validation.ipynb` to verify `checksums.sha256` against all `.parquet` and `.json` files before training.
- **Security:** Never upload `.env`, database credentials, or broker secrets to Google Drive or Colab.
