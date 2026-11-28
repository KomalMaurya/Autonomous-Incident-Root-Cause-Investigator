---
service: checkout-api
doc_type: runbook
severity: SEV-1
last_verified: 2026-10-15
---

# Runbook: checkout-api 504 Gateway Timeout

## Symptoms
- Elevated HTTP `504 Gateway Timeout` responses on `POST /v1/checkout`.
- Downstream callers `api-gateway-edge`, `web-storefront`, and `mobile-bff` report increased 5xx error rates.
- `checkout-api` CPU and memory remain normal (<35% CPU), while p99 latency spikes to ~10,000ms.

## Critical Triage Warning (Red Herring Check)
Do NOT blindly restart `checkout-api` pods on `504 Gateway Timeout` alerts! `checkout-api` is an orchestration edge-core service with hard synchronous HTTP dependencies on `payment-service`, `inventory-service`, `order-service`, and `auth-service`. Restarting `checkout-api` drops in-flight carts without fixing upstream saturation.

## Step-by-Step Verification
1. Inspect `checkout-api` error logs to identify which upstream endpoint timed out (`payment-service /v1/authorize`, `inventory-service /v1/reserve`, or `order-service /v1/orders`).
2. Check `get_recent_deployments` on the implicated upstream service within the last 2 hours.
3. Inspect upstream service saturation metrics (`db_pool_utilization_pct`, `latency_p99_ms`, `http_5xx_rate_pct`) before taking any action on `checkout-api`.
4. Only restart or scale `checkout-api` if `checkout-api` itself shows CPU > 85%, OOMKills, or a recent deployment on `checkout-api`.
