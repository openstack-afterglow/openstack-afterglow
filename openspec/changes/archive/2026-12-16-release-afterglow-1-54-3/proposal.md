# Release Afterglow 1.54.3

## Why
Lumen chats that loaded the DNS tools failed with provider_failed; `dns_zone_create` exposed a `const` schema.

## What changes
- Remove the single-value `type` argument (zones are always PRIMARY); registry test bans `const`.

## Impact
DNS tools usable from Lumen chat.
