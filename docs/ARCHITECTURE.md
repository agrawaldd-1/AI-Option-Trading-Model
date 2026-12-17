# System Architecture — NIFTY Options AI (V1)

## 1. Architectural Style

V1 uses a **modular monolith with independent background workers**, avoiding premature microservices, Kafka, or Celery complexity. Each of the 19 blueprint modules is isolated behind clean Python package boundaries so components can be tested independently and evolved later if needed.

### Layered Dependency Flow

```text
[External Providers: FYERS / Upstox / NSE Reports / News]
                        │
                        ▼
[Layer 1: Data Infrastructure]
  Providers -> Normalizers -> Validators -> Instrument Master
  Storage: PostgreSQL (operational/audit) + Parquet (immutable historical)
                        │
                        ▼
[Layer 2: Analysis & Research Engines]
  Multi-TF Trend | Indicators | Candlesticks | Market Structure
  Chart Patterns | Intraday Setups | Options Chain | Volatility | News | ML
                        │
                        ▼
[Layer 3: Decision & Independent Risk Layer]
  Safety Gates -> Signal Fusion -> Contract Selection -> Risk Engine
  Output: BUY_CE | BUY_PE | NO_TRADE (with full evidence record)
                        │
                        ▼
[Layer 4: Execution & Presentation]
  Paper Trading Engine | Backtesting Engine | Notifications
  FastAPI (REST + WebSockets) -> React + Vite + Lightweight Charts
```

---

## 2. Critical Architectural Corrections & Design Decisions

1. **Data-First Sequencing:** No ML model or strategy optimization is permitted before historical data quality and provider parity are verified (Gates A & B).
2. **Historical Options Separation:** Historical option-contract candles (`option_candles`) are modeled separately from point-in-time option-chain snapshots (`option_chain_snapshots` + `option_chain_snapshot_items`) and bid/ask quotes (`option_quotes`).
3. **Timestamp Convention:** All timestamps are stored in UTC in PostgreSQL and converted to `Asia/Kolkata` (`+05:30`) at API/display boundaries. Candle timestamps represent a single documented convention (candle-start or candle-close, enforced uniformly across providers and backtesting).
4. **Effective-Dated Instrument Master:** Lot sizes, tick sizes, and expiry calendars change over time; `instrument_master_history` tracks effective date ranges so historical sizing and expiry mapping remain accurate.
5. **Independent Risk Engine:** Risk rules cannot be bypassed by ML scores or LLM outputs. Any `DELAYED`, `INCOMPLETE`, `INVALID`, or `UNAVAILABLE` data status forces `NO_TRADE`.
6. **Point-in-Time News:** News records store both `published_at` and `ingested_at` / `available_at` to prevent look-ahead leakage during historical replay.
7. **Redis Usage:** Optional; used only if caching/pub-sub is justified. PostgreSQL remains the source of truth.

---

## 3. Technology Stack

| Layer | Technology |
| --- | --- |
| Backend API | Python, FastAPI, Pydantic, Uvicorn |
| Data & Indicators | Pandas, NumPy, TA-Lib / pandas-ta (after compatibility test) |
| Machine Learning | scikit-learn, XGBoost, LightGBM (after evaluation) |
| Database & Migrations | PostgreSQL, SQLAlchemy, Alembic |
| Historical Research Store | Apache Parquet |
| Scheduling | APScheduler (initial) |
| Frontend | React, JavaScript, Vite, React Router, Axios, Tailwind CSS, Lightweight Charts, Lucide React |
| Testing & Ops | Pytest, HTTPX, Docker, Docker Compose, GitHub CI |
