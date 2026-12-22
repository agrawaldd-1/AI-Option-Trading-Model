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
