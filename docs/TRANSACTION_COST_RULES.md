# Estimated Transaction Cost & Slippage Rules (`v1.0.0`)

**Schedule Label:** `ESTIMATED_RESEARCH_SCHEDULE_V1` (`estimated_only = true`)  
These are **configurable research estimates**, not actual historical or live broker billing.

- **Brokerage:** `20.00 INR` per order (`40.00 INR` round-trip).
- **STT (Sell Side):** `0.10%` of sell turnover.
- **Exchange Transaction Charges:** `0.03503%` of total turnover.
- **SEBI Turnover Charges:** `0.0001%` of total turnover.
- **Stamp Duty (Buy Side):** `0.003%` of buy turnover.
- **GST:** `18%` on `(brokerage + exchange_txn + sebi)`.
- **Slippage (`slippage.py`):** `0.50%` entry slippage + `0.50%` exit slippage (+ optional `0.50%` adverse gap buffer).
