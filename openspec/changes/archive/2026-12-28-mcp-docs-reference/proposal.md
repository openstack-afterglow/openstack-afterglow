# MCP tool reference and release notes in the docs

The owner asked for the usable MCP features to be documented like an API reference, apart from the guides by tabs, with a way to choose an MCP and check permissions, and for release notes to be readable inside the docs.

- `/docs` gets three tabs with real URLs: Guides (`/docs`), MCP (`/docs/reference/mcp`), Release notes (`/docs/changelog`).
- MCP tab: overview and connection methods (OAuth client, personal key, catalogue versions and why to reconnect), a permission selector and one reference page per service with tools. Each tool lists read/write, project role, OAuth scope, approved operation, service authorization, preview/confirmation, arguments, result fields, errors, an example call and the matching console screen.
- Tool data is generated from the backend registry (`backend/scripts/generate_mcp_reference.py` -> `frontend/src/lib/docs/mcp/reference.json`); `backend/tests/test_mcp_reference.py` fails when it drifts.
- Selector: signed-out readers see the static table; signed-in readers can check which tools their project role and existing MCP connections allow, using only existing read endpoints (`mcp-projects?preview=true`, `mcp-tokens`, `mcp-oauth/grants`).
- `mcp-tokens` and `mcp-oauth/grants` now also return each project's consented `operations` (never Keystone roles).
- Release notes are generated from `CHANGELOG.md` (`frontend/scripts/changelog-data.mjs`, run by `npm run build`; a unit test fails when the checked-in JSON is stale).

No schema, migration or dependency change.
