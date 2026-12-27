## Why
Owner asked for a decode effect on streaming chat answers and for one shared drag-to-reorder interaction on every orderable list.

## What Changes
- Newly streamed chat characters are briefly painted as scrambled glyphs and resolve left to right; the DOM text is never altered.
- One `reorderable` Svelte action (pointer and keyboard) replaces per-screen ordering code on model lists, model tiers, provider accounts/credentials and workspace display order.

## Impact
Frontend only. No API, schema or dependency change.
