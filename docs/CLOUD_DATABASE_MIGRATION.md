# Cloud Database Migration Plan (`CLOUD_OPERATIONAL` vs `LOCAL_RESEARCH`)

## Dependency Audit (Derived from `upstream_pipeline.py`)
`run_upstream_analysis_for_completed_candle` loads:
- `5m`: `800` `VALID` candles (~10.7 sessions) for EMA/SMA-200, RSI, MACD, ATR, ADX, and intraday session warm-up.
- `15m`: `250` `VALID` candles (~10 sessions).
- `1h`: `250` `VALID` candles (~36 sessions).
- `1d`: `250` `VALID` candles (~1 trading year for 200-SMA & VIX/RV percentiles).

## Table-by-Table Plan
| Table | Cloud Requirement | Required History | Est. Initial Size | Retention / Archival |
| :--- | :--- | :--- | :--- | :--- |
| `instruments` | Mandatory | NIFTY50, INDIAVIX + active options | < 0.5 MB | Permanent |
| `market_candles` | Mandatory | 800 `5m`, 250 `15m`/`1h`/`1d` per index + live | ~2 MB | Warm-up + live holdout |
| `market_features` | Mandatory | `ONLINE_LIVE_FEATURES_V1` + `CANONICAL_99_LIVE_V1` | ~5 MB | Preserve all holdout rows |
| `structure_state_snapshots`, `market_structure_events`, `detected_patterns`, `detected_setups`, `detected_chart_patterns`, `volatility_snapshots`, `market_context_snapshots` | Mandatory | Recent live/warm-up (`1.0.1-live` / `1.0.0-live`) | ~5 MB | Warm-up + live session |
| `model_versions`, `ml_model_evaluations` | Mandatory | Frozen primary `full_99_baseline_control_binary_lr_*` | < 0.5 MB | Permanent |
| `ml_research_decision_logs`, `strategy_decision_ledger` | Mandatory | `LIVE_SHADOW` & `ONLINE_LIVE_STRATEGY_V1` | ~2 MB | Permanent holdout evidence |
| `broker_oauth_sessions`, `live_ingestion_jobs`, `live_feed_health`, `websocket_sessions`, `data_gap_records` | Mandatory | Operational state | < 1 MB | Permanent / rolling logs |
| `option_quotes` | Live capture | Live session quotes | 0 MB initial | Bounded by `DB_STORAGE_CRITICAL_MB=920` |

- Local research DB (`6,973.68 MB`) is never modified or migrated destructively.
- Bootstrap helper: `bootstrap_cloud_operational_db` in `backend/app/services/cloud_db.py` (idempotent `on_conflict_do_nothing`).
