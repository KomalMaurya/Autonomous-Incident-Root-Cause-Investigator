---
service: order-service
doc_type: runbook
severity: SEV-2
last_verified: 2026-10-08
---

# Runbook: order-service Kafka Consumer Lag & Async Processing Delays

## Symptoms
- `kafka-order-events` consumer group `order-fulfillment-cg` lag increases steadily above 50,000 messages.
- `order-service` async workers emit `CommitFailedError` or slow batch processing warnings, while synchronous checkout APIs remain unaffected unless `order-service` thread pools saturate.

## Verification & Remediation
1. Check `order-service` deployments for batch size or consumer poll interval changes (`KAFKA_MAX_POLL_RECORDS`, `KAFKA_SESSION_TIMEOUT_MS`).
2. Verify `inventory-service` synchronous reservation latency, since slow `inventory-service` calls block `order-service` consumer threads.
3. Scale `order-service` consumer replicas up to match partition count or revert offending `services/order-service/config/prod.yaml` changes.
