## Why

MCP clients can create, extend and cancel a booking but cannot end a running one ("지금 끝내기").

## What Changes

- Add `afterglow_reservation_finish` (catalogue 5) calling the same `finish_reservation` service as the web route.
- Preview and confirmation, `mcp:write`, per-project `update` consent, project member role, ledger and activity records.
- MCP layer only; reservation service and API are unchanged.
