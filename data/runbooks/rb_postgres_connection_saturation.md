---
service: postgres-payments-primary
doc_type: runbook
severity: SEV-1
last_verified: 2026-09-30
---

# Runbook: postgres-payments-primary Connection & Lock Saturation

## Symptoms
- `payment-service` reports SQL query timeouts or connection acquisition delays.
- `postgres-payments-primary` shows either high CPU (>85%), high `lock_wait_time_ms` (>250ms), or `active_connections` approaching `max_connections` (200).

## Triage Decision Matrix
- **Case A (Database Saturated):** `active_connections >= 180` AND (`cpu_utilization_pct > 80` OR `lock_wait_time_ms > 200`). Inspect `pg_stat_activity` for long-running unindexed queries or table locks, and terminate blocking maintenance queries.
- **Case B (Client Pool Misconfiguration):** `active_connections` on `postgres-payments-primary` is LOW (e.g., `5 / 200`), `cpu_utilization_pct` is normal (<40%), and `lock_wait_time_ms` is low (<10ms), while `payment-service` shows `db_pool_utilization_pct == 100%`. Do NOT scale RDS or restart Postgres; fix `DB_MAX_POOL_SIZE` in `payment-service` config!
