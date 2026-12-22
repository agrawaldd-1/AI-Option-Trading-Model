# FYERS Setup Guide (Read-Only Market Data)

## 1. Docker Host Port Verification
In `docker-compose.yml`, the backend container listens on port `8000` and maps to host port **`8001`** (`8001:8000`).
Verify with:
```powershell
docker compose port backend 8000
# Expected output: 0.0.0.0:8001
```
Set your FYERS Developer Portal Redirect URL to:
```
http://127.0.0.1:8001/api/v1/broker/auth/callback
```

## 2. Environment Variables
Configure the following in `backend/.env` (never commit `.env` or real tokens/keys):
```env
FYERS_CLIENT_ID=<your-fyers-client-id>
FYERS_SECRET_KEY=<your-fyers-secret-key>
FYERS_REDIRECT_URI=http://127.0.0.1:8001/api/v1/broker/auth/callback
FYERS_TOKEN_ENCRYPTION_KEY=<generate-fernet-key-below>
FYERS_PLAN_TIER=STANDARD
FYERS_WEBSOCKET_ENABLED=false
FYERS_DATA_ENABLED=false
FYERS_ORDER_EXECUTION_ENABLED=false
LIVE_TRADING_ENABLED=false
```
Generate a dedicated `FYERS_TOKEN_ENCRYPTION_KEY` (do **not** reuse `SECRET_KEY`):
```powershell
docker exec nifty_options_backend python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

## 3. Safety Locks
- `FYERS_ORDER_EXECUTION_ENABLED` must remain `false`. Startup configuration validation rejects `FYERS_ORDER_EXECUTION_ENABLED=true`.
- `LIVE_TRADING_ENABLED` must remain `false`.

## 4. Minimal Real OAuth & REST Connectivity Smoke-Test (Streaming Disabled)
1. Ensure `FYERS_WEBSOCKET_ENABLED=false`, `FYERS_ORDER_EXECUTION_ENABLED=false`, and `LIVE_TRADING_ENABLED=false`.
2. Verify `/api/v1/broker/status` reports `credentials_configured: true`, `authenticated: false`, `connectivity_verified: false`.
3. Generate the OAuth login URL via `GET http://127.0.0.1:8001/api/v1/broker/auth/login-url` (with header `X-Risk-Auth-Token: <RISK_OPERATOR_API_KEY>`) and open `login_url` in your browser.
4. After FYERS login redirects to `http://127.0.0.1:8001/api/v1/broker/auth/callback`, verify `GET http://127.0.0.1:8001/api/v1/broker/auth/status` shows `authenticated: true` and `token_present: true` (raw tokens are never returned or logged).
5. Run `POST http://127.0.0.1:8001/api/v1/broker/verify-connectivity` (with `X-Risk-Auth-Token`) to confirm `connectivity_verified: true` via read-only `GET /profile`.
6. When finished, call `POST http://127.0.0.1:8001/api/v1/broker/disconnect` to revoke the session.
