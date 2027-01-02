## Why

Personal chat settings currently show domain-owned service keys to domain managers alongside their personal keys. Separate these views so personal settings show only the signed-in user's personal keys and shared inventory has one dedicated management location.

## What changes

- Keep personal key actions and the existing manager credit-pool card in chat settings; remove domain key queries and controls from that surface.
- Add **API 키 관리** under **사용자·접근 관리**. Current domain managers can issue/revoke service keys and read masked metadata for personal keys of users whose home domain matches the active domain.
- Allow only `GET` on the exact Lumen browser proxy route `/api/v1/chat/service-keys/member-keys`; retain the current domain-manager check and no-store transport.

## Impact

Afterglow browser navigation, chat settings, IAM inventory, and Lumen proxy contracts. Lumen owns the key data and must provide the member inventory and creator-name projection. No Afterglow schema change.
