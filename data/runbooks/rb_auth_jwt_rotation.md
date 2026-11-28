---
service: auth-service
doc_type: runbook
severity: SEV-1
last_verified: 2026-08-19
---

# Runbook: auth-service JWT Signing Key Rotation Failure

## Symptoms
- Sudden burst of HTTP `401 Unauthorized` or `403 Forbidden` responses from `api-gateway-edge` and `checkout-api`.
- `auth-service` logs `InvalidSignatureError` or `JWKS key kid not found in cache`.
- Note: JWT key rotation failures produce HTTP `401`/`403` errors immediately (<50ms), NOT `504 Gateway Timeout` errors.

## Verification & Remediation
1. Confirm `GET /.well-known/jwks.json` on `auth-service` returns both the previous and active signing key IDs (`kid`).
2. Check `services/auth-service/config/prod.yaml` for premature removal of `JWT_PREVIOUS_PUBLIC_KEY_ID` during rotation window.
3. Roll back the key-retirement commit or restore the dual-key grace window (`JWT_GRACE_PERIOD_HOURS: 24`).
