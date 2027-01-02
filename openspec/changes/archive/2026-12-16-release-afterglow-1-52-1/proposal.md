# Release Afterglow 1.52.1: no stale chat-run reads after the first-paint bundle

## Why
1.52.0 kept every bundled chat section warm for 30 s. Chat runs are created and cancelled through `fetchWithAuth`, which never fenced the read cache, so a run started within 30 s of opening chat could be followed by the boot snapshot of active runs, usage and conversations (an empty active-run list also clears running markers and can detach an attached compaction run).

## What Changes
- `api.prefetchBundle` warms only the sections named in `warm`; others only serve readers that join the in-flight bundle. ChatPanel warms agents and workspaces.
- `createChatRun` and `cancelChatRun` fence the scope's cached reads with `beginMutationCacheFence`.
- Tests: a non-warm section is re-read; a run create or cancel makes the next active-run read hit the network even for a warm section.

## Impact
Frontend only.
