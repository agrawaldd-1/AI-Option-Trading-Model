# Phase 2 Data Dictionary — PostgreSQL Tables

## 1. `instruments`
| Column | Type | Nullable | Description |
| --- | --- | --- | --- |
| `id` | `INTEGER` PK | No | Internal surrogate key |
| `provider` | `VARCHAR(32)` | No | Provider name (`fyers`, `nse_bhavcopy`, etc.) |
| `provider_instrument_id` | `VARCHAR(128)` | No | Exact provider ID (unique per provider) |
| `exchange` | `VARCHAR(16)` | No | Exchange code (`NSE`) |
| `underlying` | `VARCHAR(32)` | No | Underlying symbol (`NIFTY`, `INDIAVIX`) |
| `symbol` | `VARCHAR(128)` | No | Exact provider trading symbol |
| `instrument_type` | `VARCHAR(16)` | No | `INDEX`, `OPTION`, `FUTURES`, `EQUITY` |
| `option_type` | `VARCHAR(4)` | Yes | `CE` or `PE` for options |
| `strike_price` | `NUMERIC(14,4)` | Yes | Option strike price |
| `expiry_date` | `DATE` | Yes | Option/futures expiry date |
| `lot_size` | `INTEGER` | Yes | Contract lot size |
| `tick_size` | `NUMERIC(10,4)` | Yes | Minimum price increment |
| `metadata_source` | `VARCHAR(64)` | No | Source endpoint/file |

## 2. `market_candles`
| Column | Type | Nullable | Description |
| --- | --- | --- | --- |
| `id` | `BIGINT` PK | No | Surrogate key |
| `instrument_id` | `INTEGER` FK | No | References `instruments.id` |
| `timestamp` | `TIMESTAMPTZ` | No | Candle start timestamp (UTC) |
| `timeframe` | `VARCHAR(8)` | No | `1m`, `5m`, `15m`, `1h`, `1d` |
| `open`, `high`, `low`, `close` | `NUMERIC(18,6)` | No | Exact OHLC prices |
| `volume` | `BIGINT` | No | Traded volume (`>= 0`) |
| `open_interest` | `BIGINT` | Yes | OI when supplied (`NULL` if unavailable) |
| `implied_volatility`, `delta`, `gamma`, `theta`, `vega` | `NUMERIC(12,6)` | Yes | Greeks/IV when supplied (`NULL` if unavailable) |
| `provider` | `VARCHAR(32)` | No | Provenance provider |

## 3. `raw_market_data`, `ingestion_jobs`, `data_quality_reports`
- `raw_market_data`: Immutable JSON response payloads + request/received timestamps + `ingestion_batch_id`.
- `ingestion_jobs`: Batch status (`RUNNING`, `COMPLETED`, `DRY_RUN`, `FAILED`), received/inserted/updated/rejected counts.
- `data_quality_reports`: Duplicate, missing timestamp, invalid OHLC, zero-volume, missing OI/Greeks, and gap counts per job.
