# Cloud Resource Benchmark (512 MiB Container Limit)

| Metric | Local Dev (`nifty_options_backend`, `--reload`) | Prod Cloud Image (`aioptiontrading-backend:prod`, `--memory=512m`) |
| :--- | :--- | :--- |
| Cold Startup RSS / Peak RSS | — | **234.39 MiB** / **234.39 MiB** |
| Steady-State RSS / Peak RSS | **499.6 MiB** (2 processes) | **238.48 MiB** / **238.48 MiB** (1 worker, 6 threads) |
| 1,000-Row Parity Peak RSS | — | **220.04 MiB** (217.95 MiB RSS) |
| Headroom under 512 MiB | 12.4 MiB | **273.52 MiB** (>53% headroom) |

## Optimizations Applied (`perf(phase17a)`)
- Disabled `--reload`; single Uvicorn worker (`--workers 1 --no-access-log`).
- Pinned `OMP_NUM_THREADS=1`, `OPENBLAS_NUM_THREADS=1`, `MKL_NUM_THREADS=1`, `NUMEXPR_NUM_THREADS=1`, `MALLOC_ARENA_MAX=2`.
- Added in-process joblib artifact caching (`_ARTIFACT_CACHE` in `registry/__init__.py`) so frozen models load once per process.
- Lazy-imported `pyarrow.parquet` in `discovery.py` and `legacy_import.py`; excluded `pyarrow` and `pytest` from `backend/requirements-cloud.txt`.
- Bounded SQLAlchemy pool (`DB_POOL_SIZE=3`, `DB_MAX_OVERFLOW=2`, `DB_POOL_RECYCLE=300`).
