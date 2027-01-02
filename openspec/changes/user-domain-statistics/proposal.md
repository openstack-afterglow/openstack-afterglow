# User and domain statistics for the Lumen administrator

## Why
The administrator's "user quota" screen was empty until a domain was chosen and listed only quota numbers, "domain credit pools" showed balances without saying who spent them, and service keys had a separate inventory the administrator does not manage (each domain does).

## What changes
- **User statistics** (`/admin/chat/users`, was user quotas) opens on this month's heaviest users and service keys across every domain: input/output tokens, requests, conversations, credits and USD, the share paid by a domain pool, last use and domain. Period (this month, 7, 30, 90 days), domain and sort are optional filters. The same row shows the governing monthly/weekly limit and adjusts or resets it. A service key appears as one user row without a personal limit.
- **Domain statistics** (`/admin/chat/domains`, was domain credit pools) shows each domain's usage, active users and service keys next to its prepaid pool, opens who used how much (`user-usage?domain_id=`) and keeps top-up and pool settings. Usage recorded before Lumen stored a domain is one "no recorded domain" card.
- The Lumen menu is provider, model, tool, chat, user, domain statistics; the service-key inventory page is removed.
- Lumen adds `GET /v1/admin/stats/user-usage` and `GET /v1/admin/stats/domain-usage` (no schema change); both fail with 503 rather than an empty list.

## Non-goals
- Text volume is counted in tokens; no character counts are stored.
- Users and service keys with no usage in the period are not listed. The BFF still allows `GET admin/service-keys`; only the screen is gone.
- No release or deployment is part of this change.
