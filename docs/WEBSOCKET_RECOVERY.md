# WebSocket Recovery & Gap Handling

## Connection Management
- `backend/app/services/broker/fyers/websocket_client.py` and `subscriptions.py` manage symbol subscriptions, heartbeats, and exponential-backoff reconnection.
- Every WebSocket session lifecycle is recorded in `WebSocketSessionRecord`.

## Gap Detection & Backfill
- `backend/app/services/live_data/gap_recovery.py` monitors expected 1-minute / 5-minute intervals during active market hours.
- When a disconnect or missed tick window occurs, a `DataGapRecord` is created with `[gap_start, gap_end]`.
- Upon reconnection, gap recovery fetches missed historical candles via REST (`historical_data.py`), normalizes and validates them, and marks the gap resolved once continuity is verified.
