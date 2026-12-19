# Economic Event Rules (v1.0.0)

- **Point-in-Time Visibility:** Historical event schedules are visible only when `schedule_known_at <= as_of`; `actual_value` and `actual_release_at` are masked as `null` until `actual_release_at <= as_of` and `available_at <= as_of`.
- **Lifecycle & Risk Windows:** Supports `SCHEDULED`, `APPROACHING`, `ACTIVE`, `RELEASED`, `COMPLETED`, `CANCELLED`, `RESCHEDULED`, `UNKNOWN`. High-impact pre/post windows (`120m` / `60m`) produce `CRITICAL` risk; approaching (`240m`) produces `HIGH` risk. Empty/unverified calendars return `UNKNOWN` risk (`ECONOMIC_EVENT_COVERAGE_UNKNOWN`), never `LOW`.
