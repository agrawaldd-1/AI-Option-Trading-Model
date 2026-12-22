# Phase 12 Risk Engine Test Scenarios (`backend/tests/test_phase12_risk_engine.py` & `frontend/tests/RiskManagement.test.jsx`)

1. **Configuration Validation:** Rejects `live_trading_enabled=true` and inconsistent capital/exposure bounds; validates SHA-256 config hash.
2. **Transaction Costs, Sizing & Zero Lots:** Verifies round-trip cost estimation, whole-lot flooring with verified lot sizes, separate `max_premium_at_risk_inr`, and `ZERO_PERMISSIBLE_LOTS` rejection on insufficient capital.
3. **Contract & Data-Quality Rejections:** Rejects `is_eod_only=true` (`EOD_OPTION_PRICE_NOT_EXECUTABLE_INTRADAY`), `lot_size_verified=false` (`UNVERIFIED_CONTRACT_LOT_SIZE`), and wide spreads (`EXCESSIVE_BID_ASK_SPREAD`).
4. **Leakage & ML Provenance:** Rejects look-ahead timestamps (`LOOKAHEAD_TIMESTAMP_VIOLATION`), diagnostic/unauthorized ML payloads (`DIAGNOSTIC_OR_UNAUTHORIZED_ML_INPUT`), and duplicate episode keys (`duplicate_episode_reused=true`).
5. **Session & Expiry Restrictions:** Rejects post-cutoff (`AFTER_ENTRY_CUTOFF`) and expiry-day trades (`EXPIRY_DAY_TRADING_DISALLOWED`).
6. **Kill-Switch Priority & Auth:** Rejects unauthorized `POST /api/v1/risk/kill-switch/halt` (`401`), verifies `MANUAL_HALT` overrides valid proposals (`KILL_SWITCH_MANUAL_HALT`), and verifies authorized `RESET`.
7. **Frontend Dashboard:** Verifies `RiskManagement.jsx` renders capital overview, `RESEARCH_ONLY (Execution Disabled)` badge, `SYNTHETIC_FIXTURE` label, and EOD unavailability notice.
