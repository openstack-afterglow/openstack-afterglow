# Release Afterglow 1.37.3

## Why
The domain statistics called all no-domain usage "before Lumen recorded domains", but production showed it is mostly personal API key usage (a key belongs to its owner and is paid from the owner's wallet). The chat statistics page clipped numbers, overflowed its model table and listed users that user statistics already covers. Chat API calls were also slow because Lumen authenticated against Keystone with a fresh password login per call.

## What changes
- Lumen 0.6.26: shared admin Keystone client, service-identity names for administrator statistics, `api_keys` and the web/API split in `user-usage`, `unattributed` in `domain-usage`.
- Afterglow 1.37.3: personal key card and key names, top-10 models with show all, no per-user table, layout fixes.
- No SQL migration. Rollout: Lumen first, then per-controller reconfigure with `--skip-tags haproxy`.
