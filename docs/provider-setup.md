# Market Data Provider Setup — FYERS API V3

## 1. Environment Variables (`backend/.env`)

Copy `backend/.env.example` to `backend/.env` (never commit `.env` to Git):

```env
MARKET_DATA_PROVIDER=fyers
FYERS_CLIENT_ID=your_app_id
FYERS_SECRET_KEY=your_secret_key
FYERS_REDIRECT_URI=http://localhost:8001/callback
FYERS_ACCESS_TOKEN=your_access_token
FYERS_API_BASE_URL=https://api-t1.fyers.in/api/v3
FYERS_DATA_API_BASE_URL=https://api-t1.fyers.in/data
FYERS_WEBSOCKET_ENABLED=false
MARKET_DATA_TIMEZONE=Asia/Kolkata
MARKET_DATA_REQUEST_TIMEOUT=30
MARKET_DATA_MAX_RETRIES=3
```

## 2. Testing Connectivity

1. Start the stack: `docker compose up -d`
2. Check status: `GET http://localhost:8001/api/v1/market-data/providers/status`
3. Test authentication: `POST http://localhost:8001/api/v1/market-data/providers/test-connection`

## 3. Known Plan Restrictions & Common Errors

- **FYERS Standard vs. Prime:** Standard plans limit expired intraday F&O requests to 10 requests/day; Prime plans allow broader rate limits and NSE history from October 2018.
- **401 / -16 Auth Error:** `FYERS_ACCESS_TOKEN` is missing, malformed, or expired. Re-authenticate and update `.env`.
- **429 Rate Limit:** Client automatically retries with exponential backoff up to `MARKET_DATA_MAX_RETRIES`, then returns HTTP `429`.
