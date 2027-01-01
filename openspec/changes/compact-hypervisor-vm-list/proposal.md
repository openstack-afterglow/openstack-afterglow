## Why

The hypervisor detail drawer listed the same instances twice (a chip list above a table), showed long domain, project and flavor IDs in every row, and had one sort/filter button per column.

## What Changes

- Keep one VM list (`HypervisorInstanceList.svelte`) with its open and move actions; remove the chip list.
- Show domain and project by name with the full ID on hover and copy, a short server ID, and the flavor on one line.
- Replace the per-column buttons with one settings icon (sort, multi-value filters, select all, clear) and one search box across name, ID, domain, project, status and flavor.
- Add opt-in `iconTrigger` and `selectAll` props to the shared `TableFilterSheet`; defaults keep other tables unchanged.

## Impact

Frontend only. No API or schema change.
