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


## Phase 11A.1 Updates (`dataset_v1.0.1`)
- **Immutable Exports (`data/ml_exports/dataset_v1.0.1/`):**
  - `Spot 15m` (`99` features): `83,337` accepted / `6,438` rejected (`df55895b69be48f8458ea085`).
  - `Spot 30m` (`99` features): `79,764` accepted / `10,011` rejected (`2715a26e3ea5f792b34eb4fb`).
  - `Spot 60m` (`99` features): `72,618` accepted / `17,157` rejected (`666b1377cfe71cc4f4afbfc9`).
  - `Derivatives 15m` (`108` features): `49,840` accepted / `39,935` rejected (`52e1a21d361965460c66560b`).
- **Portable Colab Bundle:** `nifty_ml_colab_bundle.zip` (`ml_exports/dataset_v1.0.1/`, `training/`, `notebooks/`, `configs/ml.yaml`).
