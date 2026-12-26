# Admin quota lease wait and OIDC discovery resilience

## Why

Production logs (2026-12-09) showed two independent failures behind admin quota saves:

- Quota `PUT` used a fail-fast role-graph lease. The background managed-flavor reconciler holds that lease for whole passes (about 42% of sampled time) and only yields to registered waiters, so saves were rejected with `409 Another role change is in progress`.
- Every authenticated request of an SSO session re-ran live OIDC discovery for the operator-configured provider (twice per request, with several DNS lookups). A DNS/IdP stall raised a bare `TimeoutError` that was not mapped, so unrelated API calls failed with the generic authentication 503 after 11-46 seconds.

## What Changes

- `domain_quotas.update_project` registers as a lease waiter (`wait=True`, up to 15 s).
- Session policy checks use a per-process, single-flight, 300 s discovery cache with bounded stale-on-error (1 h); login/authorize/callback reads stay fresh. A bare `TimeoutError` becomes `DomainAuthProviderError`.
- The admin quota screen maps lease conflicts to a localized message.

## Verification

Backend: `test_domain_auth.py`, `test_domain_quotas.py` plus the affected IAM/auth suites, `ruff`. Frontend: `QuotaScopes.test.ts`, `npm run check`, i18n checks. Architecture guard restamped. No production change is made by this change.
