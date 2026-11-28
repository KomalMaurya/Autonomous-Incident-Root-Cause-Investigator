---
service: payment-service
doc_type: post_mortem
severity: SEV-1
last_verified: 2026-09-22
---

# Post-Mortem PM-2025-11: payment-service QueuePool Exhaustion & Cascading Checkout 504s

## Incident Summary
In November 2025, `checkout-api` triggered a SEV-1 `504 Gateway Timeout` page across `web-storefront` and `mobile-bff`. Initial responders suspected PostgreSQL (`postgres-payments-primary`), but database CPU was under 30% and active connections were only 5 out of 200.

## Root Cause
A configuration template change deployed to `payment-service` accidentally reduced `DB_MAX_POOL_SIZE` from `50` to `5` in `services/payment-service/config/prod.yaml`. Under normal production traffic, all 5 SQLAlchemy pool connections were immediately occupied, causing `payment-service` workers to block for 10s (`DB_POOL_TIMEOUT_SEC: 10`) and fail with:
`sqlalchemy.exc.TimeoutError: QueuePool limit of size 5 overflow 0 reached, connection timed out`.

## Distinguishing Signals
- `payment-service` metrics show `db_pool_utilization_pct == 100.0` while `postgres-payments-primary` shows `active_connections` far below `max_connections` (e.g., 5/200) and normal CPU (~20-35%).
- `payment-service` has a recent deployment touching `services/payment-service/config/prod.yaml`.
- `checkout-api` logs show `UpstreamRequestTimeout` calling `payment-service /v1/authorize`.

## Verified Remediation
1. Restore `DB_MAX_POOL_SIZE: 50` in `services/payment-service/config/prod.yaml` (or roll back the offending `payment-service` release).
2. Open a Pull Request modifying `services/payment-service/config/prod.yaml` with the config diff and attach the deployment SHA and `QueuePool` error logs.
3. Verify `db_pool_utilization_pct` drops below 40% and `checkout-api` 5xx rate recovers to < 0.1%.
