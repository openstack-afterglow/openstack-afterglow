## Why

A slow cloud provider should not delay unrelated content. Refresh should preserve the last known data and make changes legible without moving the page.

## What Changes

- Load dashboard summary and quotas independently through their existing overview endpoints.
- Keep loading inside content slots and retain same-owner data during refresh or range selection.
- Share accessible, reduced-motion-aware digit transitions across data summaries.
- Audit the remaining routes separately, including reservation screens owned by parallel work.

## Impact

Frontend only; no endpoint, persistence or deployment changes. The dashboard trades one combined request for two independently readable responses.
