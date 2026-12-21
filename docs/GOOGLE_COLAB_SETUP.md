# Google Colab Setup

- **Dependencies:** `training/requirements.txt` (`numpy`, `pandas`, `pyarrow`, `scikit-learn`, `xgboost`, `lightgbm`, `joblib`, `matplotlib`, `seaborn`, `optuna`, `shap`).
- **Checksum Verification:** Section 2 of `notebooks/nifty_options_ai_phase11_colab_training.ipynb` verifies `checksums.sha256` against all `.parquet` and `.json` files before training.
- **Security:** Never upload `.env`, database credentials, or broker secrets to Google Drive or Colab.
