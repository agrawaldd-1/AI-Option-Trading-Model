# Paper Trading User Guide

## Daily Workflow (Asia/Kolkata)
1. **Pre-Market (`08:55–09:10 IST`):** Open `/paper-trading`, unlock with your operator `X-Risk-Auth-Token` (stored in memory only), and verify `Frozen Checksums: MATCHED`, `Feed`, and `Reconciliation: PASSED`.
2. **Authorize Session:** In *Daily Report, Reconciliation & Controls*, select today's NSE trading date and click **Authorize Paper Session** (expires automatically by `15:35 IST`).
3. **Intraday Monitoring (`09:45–14:45 IST` entries; continuous exits):** Monitor open positions, latest executable bid, quote freshness (`FRESH`/`STALE`), and unrealized P&L. Use **Manual Exit** with a reason if needed.
4. **Emergency Halt:** Click **Revoke Session** to block new entries while keeping safe simulated exits active, or **Emergency Entry Halt (Kill Switch)** to halt and trigger `KILL_SWITCH_EXIT`.
5. **Post-Market (`15:15–15:40 IST`):** Mandatory square-off runs at `15:15 IST`. Any position unclosed at `15:30 IST` is marked `UNRESOLVED_EXIT` and blocks next-day entries until reconciled. Run **Run Ledger Reconciliation** and review the daily summary.
