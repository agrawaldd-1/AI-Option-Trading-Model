# FYERS Setup Guide (Read-Only Market Data)

## 1. Environment Variables
Configure the following in `backend/.env` (never commit `.env` or real tokens):
```env
FYERS_APP_ID=<your-fyers-app-id>
FYERS_SECRET_ID=<your-fyers-secret-id>
FYERS_REDIRECT_URI=http://localhost:8000/api/v1/broker/fyers/callback
FYERS_PLAN_TIER=STANDARD
FYERS_DATA_ENABLED=false
FYERS_ORDER_EXECUTION_ENABLED=false
LIVE_TRADING_ENABLED=false
```

## 2. Safety Locks
- `FYERS_ORDER_EXECUTION_ENABLED` must remain `false`. Startup configuration validation rejects `FYERS_ORDER_EXECUTION_ENABLED=true`.
- `LIVE_TRADING_ENABLED` must remain `false`.

## 3. OAuth v3 Authentication Flow
1. Ensure `FYERS_APP_ID`, `FYERS_SECRET_ID`, and `FYERS_REDIRECT_URI` are set.
2. Open `/live-market` or call `GET /api/v1/broker/fyers/auth-url` to generate the FYERS OAuth v3 login URL.
3. Complete login in the browser and allow the redirect to `/api/v1/broker/fyers/callback` (or submit the `auth_code` via `POST /api/v1/broker/fyers/token`).
4. Token metadata is persisted in `broker_token_sessions` without exposing raw secrets in logs or API responses.
