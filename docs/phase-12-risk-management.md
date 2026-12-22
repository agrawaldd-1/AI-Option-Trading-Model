# Phase 12 — Risk Management & Capital Protection Engine (`v1.0.0`)

**Status:** `RESEARCH_ONLY` (`LIVE_TRADING_ENABLED=false`, `execution_authorized=false`, `training_authorized=false`, `production_approved=false`, `holdout_status=INDEPENDENT_HOLDOUT_PENDING`, FYERS deferred, Phase 13 not started)

---

## 1. Objective & Architecture
Phase 12 implements the deterministic, fail-closed **Risk Management & Capital Protection Engine** (`backend/app/services/risk/`). It sits downstream of Phase 10.3 rule-based strategies and the frozen Phase 11D.5 ML movement filter (`full_99_baseline_control_binary_lr_906a5473`, policy `11d5.1.0`) and generates auditable `RISK_APPROVED` research trade proposals or `RISK_REJECTED` (`NO TRADE`) decisions without executing live or paper orders.

### Decision Pipeline
1. **Emergency Kill Switch** (`kill_switch.py`) — highest-priority override (`ACTIVE`, `BLOCKED`, `MANUAL_HALT`, `DAILY_LOSS_HALT`, `DRAWDOWN_HALT`, `DATA_QUALITY_HALT`, `SYSTEM_ERROR_HALT`).
2. **Account Limits** (`daily_limits.py`, `drawdown.py`, `cooldown.py`) — daily/weekly loss, max trades per session, portfolio drawdown, consecutive-loss cooldown.
3. **Session & Expiry Safeguards** (`session_control.py`) — IST entry window (`09:25–14:45`), mandatory square-off (`15:15`), expiry-day restriction, `<= 10m` staleness, look-ahead protection.
4. **Pre-Trade & Frozen ML Safeguards** (`pre_trade_filters.py`) — pinned model UID, `11d5.1.0`, `15m` horizon, `0.35357199572141323` raw threshold, rejects diagnostic-only/missing/unauthorized ML inputs.
5. **Option Contract Validation** (`contract_risk.py`) — rejects EOD-only prices, unverified lot sizes, missing/wide bid-ask spreads, low volume/OI, and out-of-range premiums.
6. **Stop-Loss, Targets, Position Sizing, Net R:R & Exposure** (`stop_loss.py`, `targets.py`, `position_sizing.py`, `risk_reward.py`, `exposure.py`).
7. **Atomic Persistence & Duplicate Prevention** (`engine.py`, `uq_risk_eval_episode`, `uq_risk_prop_episode`).

## 2. Historical Data Eligibility vs. Synthetic Validation
- **Historical Replay (`rjob_d062a2468433`, `500` Phase 10.3 signals, `13.37s`, `18.11 MB`):** `0` approved, `500` rejected (`UNAVAILABLE_OPTIONS_CHAIN_CONTRACT: 500`, `ML_RAW_SCORE_BELOW_THRESHOLD: 264`, `AFTER_ENTRY_CUTOFF: 40`, `AFTER_MANDATORY_SQUARE_OFF: 13`). No options P&L fabricated from spot returns.
- **Synthetic Validation:** Verified deterministically via `backend/tests/test_phase12_risk_engine.py` and the interactive calculator on `/risk-management`.

## 3. Phase 12.1 — Correctness & Security Hardening (`v1.0.1`, Alembic `20261222_0012`)
- **Authoritative Provenance & State Isolation:** `AUTHORITATIVE_RESEARCH` resolves ML decisions and strategy direction strictly from persisted `MLResearchDecisionLog` and `StrategyDecisionLedger`; `SYNTHETIC_DIAGNOSTIC` is non-actionable (`proposal=None`, no DB proposal writes); `HISTORICAL_REPLAY` is isolated from operational P&L and kill-switch state.
- **Quote, Calendar & Sizing Hardening:** Enforces non-null finite `quote_timestamp` freshness, NSE weekday calendar & completed 5m candle checks, unrealized losses + reserved capital + remaining daily/weekly budgets, adverse entry slippage in `required_capital_inr`, `NaN`/`inf` rejection, and separate `stop_loss_risk_inr` vs `full_premium_stress_exposure_inr`.
- **Kill Switch, Concurrency & Auth:** Live kill-switch state is checked before any duplicate reuse; `uq_risk_eval_episode_v2` / `uq_risk_prop_episode_v2` include `account_uid` and `ml_model_uid`; automatic `DAILY_LOSS_HALT` / `DRAWDOWN_HALT` triggers on operational breaches; `GET` endpoints are strictly read-only; operator auth uses dedicated `RISK_OPERATOR_API_KEY` (never `SECRET_KEY`).
- **Full Development Historical Replay (`rjob_1bce1605de15`, `batch_size=500`, `284.911s`, `54.36 MB`):** `12,547` evaluated (`train`, `validation`, `calibration`), `0` approved, `12,547` rejected (`UNAVAILABLE_OPTIONS_CHAIN_CONTRACT: 12,547`, `ML_RAW_SCORE_BELOW_THRESHOLD: 9,068`, `AFTER_ENTRY_CUTOFF: 1,059`, `AFTER_MANDATORY_SQUARE_OFF: 302`, `NON_TRADING_CALENDAR_WEEKEND: 37`, `missing_ledger_count: 0`, `missing_spot_count: 0`).
