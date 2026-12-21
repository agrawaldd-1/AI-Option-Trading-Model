# Phase 11 — Machine Learning Pipeline (`1.0.0`)

## Phase 11A Status: Complete (Awaiting Dataset Review Before Colab Training)
- **Config:** `configs/ml.yaml` (`version: 1.0.0`, `dataset_version: dataset_v1.0.0`).
- **Migration:** `1463d2e29101_add_phase_11_ml_tables.py` (`11` PostgreSQL tables).
- **Exported Datasets (`data/ml_exports/dataset_v1.0.0/`):**
  - `SPOT_RESEARCH_BASELINE` (`15m`, `95` features): `85,717` accepted / `4,058` rejected (`train=51,373`, `val=12,882`, `cal=8,562`, `test=12,882`).
  - `SPOT_RESEARCH_BASELINE` (`30m`, `95` features): `82,144` accepted / `7,631` rejected.
  - `SPOT_RESEARCH_BASELINE` (`60m`, `95` features): `74,998` accepted / `14,777` rejected.
  - `DERIVATIVES_ENRICHED_RESEARCH` (`15m`, `104` features): `51,264` accepted / `38,511` rejected (`train=30,744`, `val=7,698`, `cal=5,106`, `test=7,698`).
- **Quality & Leakage Audits:** `quality_status="PASSED"`, `leakage_status="PASSED"` (`0` violations across all 4 exports).
- **Phase 11B & 11C:** `training/` modules, unified Google Colab notebook (`notebooks/nifty_options_ai_phase11_colab_training.ipynb`), `/api/v1/ml/*` endpoints, and `/ml` React dashboard (`NOT_TRAINED`) ready.
