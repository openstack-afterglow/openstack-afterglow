## Why

Callers cannot tell why Lumen answers 429: a Lumen credit limit and a provider rate limit look the same, and no page shows call rates or refused calls.

## What changes

- A "Rate and limits" tab in the existing Lumen usage section reads `GET /v1/usage/rates`: call and token rates, peak RPM/TPM, refusals over time, per-model totals, credit limits and shared provider limits.
- The API key list shows each key's limit status and explains `GET /v1/limits`, `X-Lumen-Limit-Source` and `Retry-After`.
- A refused chat message names the exact limit and reset time, or the provider, and links to the tab.

## Limits

- Lumen owns metering, limits and refusals. The BFF forwards the route through the existing chat proxy without new code.
- A Lumen without the route answers 404; the tab, key status and guidance then stay hidden.
- No SQL migration, configuration or version change.
