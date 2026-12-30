# Cloud Data Retention & Archival Policy

## Daily Storage Growth Estimate
- Index candles (`5m`/`15m`/`1h`/`1d` for NIFTY + VIX): ~108 rows/day (~0.05 MB/day)
- Live features & upstream snapshots (`CANONICAL_99_LIVE_V1` + `ONLINE_LIVE_FEATURES_V1`): ~250 rows/day (~0.35 MB/day)
- Strategy ledger + `LIVE_SHADOW` audit logs: ~150 rows/day (~0.10 MB/day)
- **Core research evidence subtotal**: **~0.50 MB/session** (~30 MB for 60 sessions, ~65 MB for 6 months).
- **Live option quotes (`option_quotes`)**: ~22,000–40,000 rows/day (~6–12 MB/day with indexes) -> ~360–720 MB for 60 sessions; 6 months (~125 sessions) would exceed Neon Free's **1 GB** limit if unbounded.

## Fail-Closed Quota Protection
- `DB_STORAGE_WARN_MB=800.0` triggers Telegram `DB_CAPACITY_WARNING`.
- `DB_STORAGE_CRITICAL_MB=920.0` (`check_db_capacity_guard`) fails closed (`allow_writes: false`) rather than silently deleting research evidence.
- **Destructive retention is DISABLED**: No automatic deletion is enabled until a durable, lossless, checksummed $0 archival destination with verified restore testing is configured and approved by the owner.
