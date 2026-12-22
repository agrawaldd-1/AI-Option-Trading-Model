# FYERS Setup Guide (Read-Only Market Data)

## 1. Environment Variables
Configure the following in `backend/.env` (never commit `.env` or real tokens):
```env
FYERS_CLIENT_ID=<your-fyers-client-id>
FYERS_SECRET_KEY=<your-fyers-secret-key>
FYERS_REDIRECT_URI=http://localhost:8000/api/v1/broker/auth/callback
FYERS_PLAN_TIER=STANDARD
FYERS_DATA_ENABLED=false
FYERS_ORDER_EXECUTION_ENABLED=false
LIVE_TRADING_ENABLED=false
```

## 2. Safety Locks
- `FYERS_ORDER_EXECUTION_ENABLED` must remain `false`. Startup configuration validation rejects `FYERS_ORDER_EXECUTION_ENABLED=true`.
- `LIVE_TRADING_ENABLED` must remain `false`.

## 3. OAuth v3 Authentication Flow
1. Ensure `FYERS_CLIENT_ID`, `FYERS_SECRET_KEY`, and `FYERS_REDIRECT_URI` are set.
2. Open `/live-market` or call `GET /api/v1/broker/auth/login-url` (with operator auth) to generate the FYERS OAuth v3 login URL and single-use `state`.
3. Complete login in the browser and allow the redirect to `GET /api/v1/broker/auth/callback?auth_code=...&state=...`.
4. Encrypted token metadata is persisted in `broker_token_sessions` without exposing raw secrets in logs or API responses.
5. Call `POST /api/v1/broker/verify-connectivity` to verify live REST `/profile` connectivity.
