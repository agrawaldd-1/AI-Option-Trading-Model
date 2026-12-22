# Live Market Data Rules & Safeguards

1. **Read-Only Integration**: FYERS integration is strictly for market data ingestion (spot, VIX, futures, options chain, market depth, expired F&O candles). Order placement APIs are disabled and blocked at configuration level.
2. **Point-in-Time & Forming Candle Protection**:
   - Live ticks update an in-memory forming candle buffer.
   - Only completed candles (after interval close) are persisted and exposed to downstream technical indicators, strategy evaluation, and shadow ML inference.
   - Incomplete/forming candles are never treated as closed historical evidence.
3. **Regular Session Boundaries**:
   - NSE regular equity/derivatives session: `09:15:00` IST to `15:30:00` IST.
   - Ticks outside regular session boundaries or with invalid/negative prices or non-monotonic timestamps are quarantined or rejected.
4. **Shadow Inference Only**:
   - Live shadow ML inference logs predictions using the frozen primary candidate without triggering paper or live orders.
