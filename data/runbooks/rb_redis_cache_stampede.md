---
service: redis-cart-cache
doc_type: runbook
severity: SEV-2
last_verified: 2026-10-01
---

# Runbook: Redis Cart Cache Stampede & Eviction Spike

## Symptoms
- Elevated latency across `web-storefront`, `checkout-api`, and `order-service` on cart read endpoints.
- `redis-cart-cache` reports `evicted_keys_per_sec` spike, `cache_hit_ratio_pct` dropping below 50%, and memory utilization near 98%.
- Downstream `order-service` or `checkout-api` falls back to database reads, amplifying tail latency.

## Common Root Causes
1. Recent deployment in `order-service` or `checkout-api` setting `CART_TTL_SECONDS` too high (e.g. `2592000` instead of `3600`) causing rapid OOM evictions, or setting `CART_TTL_SECONDS: 1` causing instant cache misses and stampede.
2. Unbounded key growth from anonymous bot sessions without TTL jitter.

## Verified Remediation
1. Check `get_recent_deployments` for `order-service` and `checkout-api` for changes to `CART_TTL_SECONDS` in `services/order-service/config/prod.yaml`.
2. Restore `CART_TTL_SECONDS: 3600` via Pull Request rather than flushing the entire Redis cluster (which worsens the stampede).
3. Enable single-flight request coalescing if cache hit rate remains below 60% after config rollback.
