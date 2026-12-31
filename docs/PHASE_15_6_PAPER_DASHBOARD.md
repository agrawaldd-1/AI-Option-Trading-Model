# Phase 15.6 — Paper Trading Dashboard Architecture

## Overview
The Paper Trading Dashboard (`/paper-trading`, [PaperTrading.jsx](file:///c:/Users/DELL/Desktop/Full%20Stack%20Projects/AI%20Option%20Trading/frontend/src/pages/PaperTrading.jsx)) integrates securely with the 16 `/api/v1/paper/*` endpoints via [paperApi.js](file:///c:/Users/DELL/Desktop/Full%20Stack%20Projects/AI%20Option%20Trading/frontend/src/services/paperApi.js).

## Security & Operator Authentication
- **In-Memory Credential Only:** `X-Risk-Auth-Token` is held strictly in a module-scoped JS variable (`_inMemoryOperatorToken`) and cleared on Lock, `401`/`403` responses, or `beforeunload`. It is never stored in `localStorage`, `sessionStorage`, `IndexedDB`, URLs, or `VITE_*` variables.
- **Single-Operator Limitation:** The shared `RISK_OPERATOR_API_KEY` model is for single-operator research use only and does not provide multi-user RBAC. Production multi-user access requires migrating to server-managed HTTP-only session cookies behind HTTPS.
- **Zero Real Trading Controls:** No UI control exists to enable `LIVE_TRADING_ENABLED` or `FYERS_ORDER_EXECUTION_ENABLED`.

## Dashboard Views & Bounded Polling
- **Overview & Capital:** 17 precision-safe INR metrics (`Unavailable` shown for `null` values), non-synthetic historical equity curve, and 12-step IST session timeline alongside actual backend lifecycle state.
- **Live Positions & Unresolved Exposure:** `OPEN`, `PENDING_EXIT`, `UNRESOLVED_EXIT`, `CLOSED` badges, quote freshness (`FRESH`, `STALE`, `UNAVAILABLE`), and authenticated manual simulated exit with confirmation modal.
- **Orders, Fills & Trades:** Simulated order/fill/trade audit tables with quote provenance.
- **AI Decision Transparency:** Displays frozen model `full_99_baseline_control_binary_lr_906a5473` (`11d5.1.0`, `15 min`, threshold `0.35357199572141323`) with explicit notice that it predicts movement eligibility only.
- **Daily Performance, Reconciliation & Operator Controls:** Durable daily summary (`Unavailable (0 trades)` on zero-trade days), reconciliation history, and confirmation-gated Authorize, Revoke, Reconcile, and Emergency Halt controls.
- **Polling:** Bounded 5s refresh paused when tab is hidden (`document.visibilityState`), with `AbortController` cancellation and exponential backoff up to 30s on errors.
