<script lang="ts">
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
	import { t as tr } from '$lib/i18n/ns/database';
  import type { DbInstance } from '$lib/types/database';
  import StatusChip from '$lib/components/ui/StatusChip.svelte';
  import SelectionCheckbox from '$lib/components/ui/SelectionCheckbox.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import EmptyState from '$lib/components/ui/EmptyState.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
  import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
  import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import { t as tl } from '$lib/i18n/ns/common';
	import type { TableView } from '$lib/utils/tableView.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';

  let {
    instances,
		view,
    loading = false,
    refreshing,
    restarting,
    deleting,
    selectedIds = new Set<string>(),
    selectableIds = new Set<string>(),
    selectionDisabled = false,
    onToggleSelect = () => {},
    onToggleAll = () => {},
    onOpen,
    onRestart,
    onDelete,
    highlightId = null,
  }: {
    instances: DbInstance[];
		view: TableView<DbInstance>;
    /** First load: the loading state is the first body row, under the column header. */
    loading?: boolean;
    refreshing: boolean;
    restarting: string | null;
    deleting: string | null;
    selectedIds?: ReadonlySet<string>;
    selectableIds?: ReadonlySet<string>;
    selectionDisabled?: boolean;
    onToggleSelect?: (id: string) => void;
    onToggleAll?: () => void;
    onOpen: (id: string) => void;
    onRestart: (id: string, name: string) => Promise<void>;
    onDelete: (id: string, name: string) => Promise<void>;
    /** The just-created instance; only its delete control carries the tutorial anchor. */
    highlightId?: string | null;
  } = $props();
  const selectableCount = $derived(selectableIds.size);
  const selectedSelectableCount = $derived([...selectableIds].filter((id) => selectedIds.has(id)).length);
  const allSelected = $derived(selectableCount > 0 && selectedSelectableCount === selectableCount);
  const indeterminate = $derived(selectedSelectableCount > 0 && !allSelected);
  // Database backups tutorial: Trove backs up only ACTIVE instances, so the first visible one is the entry point.
  const backupTourOpenId = $derived(view.rows.find((inst) => inst.status === 'ACTIVE')?.id ?? null);
</script>

{#if instances.length > 0 && view.rows.length === 0}<p class="text-sm text-ink-2" role="status">{tl('table.noMatches')}</p>{/if}
<ResponsiveTable>
  {#snippet cards()}
    <div class="responsive-card-toolbar text-sm">
      <SelectionCheckbox checked={allSelected} indeterminate={indeterminate} disabled={selectionDisabled} ariaLabel={tr('selection.allInstances')} onclick={onToggleAll} />
      <span>{tr('selection.all')}</span><span aria-live="polite">{tr('selection.count', { count: selectedSelectableCount })}</span>
    </div>
    {#if loading}<LoadingState variant="surface" label={tl('state.loadingNamed', { name: tr('instances.title') })} />{:else if instances.length === 0}<EmptyState headline={tr('instances.empty')} description={tr('instances.emptyHelp')} />{/if}
    {#each view.rows as inst (inst.id)}
      <CompactResourceCard selected={selectedIds.has(inst.id)}>
        <div class="flex items-start gap-2"><SelectionCheckbox checked={selectedIds.has(inst.id)} disabled={selectionDisabled || !selectableIds.has(inst.id)} ariaLabel={tr('selection.item', { name: inst.name })} onclick={() => onToggleSelect(inst.id)} /><button data-tour={backupTourOpenId === inst.id ? 'database-backups-instance-open' : undefined} onclick={() => onOpen(inst.id)} class="min-w-0 break-all text-left font-medium">{inst.name}</button><StatusChip status={inst.status} /></div>
        <p class="text-xs text-ink-2">{inst.datastore?.type ?? '-'} {inst.datastore?.version ?? ''} · {tr('labels.sizeGb')}: {inst.size ?? '-'}</p>
        {#snippet details()}<p class="text-xs break-all">{inst.id}</p><p class="text-xs">{tr('labels.created')}: {inst.created_at ? inst.created_at.slice(0, 10) : '-'}</p>{/snippet}
        {#snippet actions()}
          <button onclick={() => onRestart(inst.id, inst.name)} disabled={restarting === inst.id || selectionDisabled} class="db-instances-table__action db-instances-table__restart inline-flex items-center gap-1 text-xs px-2 py-1 rounded">{#if restarting === inst.id}<LoadingState variant="control" label="" />{tr('state.restarting')}{:else}{tr('actions.restart')}{/if}</button>
          <button data-tour={highlightId === inst.id ? 'database-instances-delete' : undefined} onclick={() => onDelete(inst.id, inst.name)} disabled={deleting === inst.id || selectionDisabled} class="db-instances-table__action db-instances-table__delete inline-flex items-center gap-1 text-xs px-2 py-1 rounded">{#if deleting === inst.id}<LoadingState variant="control" label="" />{tr('state.deletingShort')}{:else}{tr('actions.delete')}{/if}</button>
        {/snippet}
      </CompactResourceCard>
    {/each}
  {/snippet}
<div class="overflow-x-auto">
  <table class="narrow-table w-full text-sm">
    <thead>
      <tr class="db-instances-table__head text-xs uppercase tracking-wide">
        <th class="text-left py-3 px-3"><div class="inline-flex items-center gap-2"><SelectionCheckbox checked={allSelected} indeterminate={indeterminate} disabled={selectionDisabled} ariaLabel={tr('selection.allInstances')} onclick={onToggleAll} /><span>{tr('selection.all')}</span><span class="db-instances-table__selection-count normal-case" aria-live="polite">{tr('selection.count', { count: selectedSelectableCount })}</span></div></th>
        <TableColumnHeader {view} columnKey="name" />
        <TableColumnHeader {view} columnKey="status" />
        <TableColumnHeader {view} columnKey="datastore" class="narrow-secondary" />
        <TableColumnHeader {view} columnKey="size" class="narrow-secondary" />
        <TableColumnHeader {view} columnKey="created" class="narrow-secondary" />
        <th class="text-right py-3 px-4 font-medium">{tr('labels.actions')}</th>
      </tr>
    </thead>
    <tbody class="motion-stagger">
      {#if loading}<TablePlaceholderRow colspan={7}><LoadingState variant="surface" label={tl('state.loadingNamed', { name: tr('instances.title') })} /></TablePlaceholderRow>{:else if instances.length === 0}<TablePlaceholderRow colspan={7}><EmptyState headline={tr('instances.empty')} description={tr('instances.emptyHelp')} /></TablePlaceholderRow>{/if}
      {#each view.rows as inst (inst.id)}
        <tr class="resource-selection-surface db-instances-table__row transition-colors" data-selected={selectedIds.has(inst.id)} in:rowEnter out:rowExit use:rowChanged={inst}>
          <td class="py-3 px-3"><SelectionCheckbox checked={selectedIds.has(inst.id)} disabled={selectionDisabled || !selectableIds.has(inst.id)} ariaLabel={tr('selection.item', { name: inst.name })} onclick={() => onToggleSelect(inst.id)} /></td>
          <td class="py-3 px-4"><button data-tour={backupTourOpenId === inst.id ? 'database-backups-instance-open' : undefined} onclick={() => onOpen(inst.id)} class="db-instances-table__name font-medium text-left max-md:block max-md:max-w-[66vw] max-md:truncate" title={inst.name}>{inst.name}</button></td>
          <td class="py-3 px-4"><StatusChip status={inst.status} /></td>
          <td class="narrow-secondary db-instances-table__detail py-3 px-4">{inst.datastore?.type ?? '-'} {inst.datastore?.version ?? ''}</td>
          <td class="narrow-secondary db-instances-table__detail py-3 px-4">{inst.size ?? '-'}</td>
          <td class="narrow-secondary db-instances-table__selection-count py-3 px-4 text-xs">{inst.created_at ? inst.created_at.slice(0, 10) : '-'}</td>
          <td class="py-3 px-4 text-right">
            <div class="flex flex-wrap justify-end gap-1">
              <button onclick={() => onRestart(inst.id, inst.name)} disabled={restarting === inst.id || selectionDisabled} class="db-instances-table__action db-instances-table__restart inline-flex items-center gap-1 text-xs px-2 py-1 rounded">{#if restarting === inst.id}<LoadingState variant="control" label="" />{tr('state.restarting')}{:else}{tr('actions.restart')}{/if}</button>
              <button data-tour={highlightId === inst.id ? 'database-instances-delete' : undefined} onclick={(e) => { e.stopPropagation(); onDelete(inst.id, inst.name); }} disabled={deleting === inst.id || selectionDisabled} class="db-instances-table__action db-instances-table__delete inline-flex items-center gap-1 text-xs px-2 py-1 rounded">{#if deleting === inst.id}<LoadingState variant="control" label="" />{tr('state.deletingShort')}{:else}{tr('actions.delete')}{/if}</button>
            </div>
          </td>
        </tr>
      {/each}
    </tbody>
  </table>
</div>
</ResponsiveTable>

<style>
  .db-instances-table__head {
    border-bottom: 1px solid var(--color-line);
    color: var(--color-ink-2);
  }

  .db-instances-table__selection-count {
    color: var(--color-ink-2);
  }

  .db-instances-table__row {
    border-bottom: 1px solid color-mix(in oklab, var(--color-line), transparent 45%);
  }

  .db-instances-table__row:hover {
    background-color: color-mix(in oklab, var(--color-surface-sunken), transparent 60%);
  }

  .db-instances-table__row[data-selected='true'] {
    background-color: var(--accent-soft);
  }

  .db-instances-table__name {
    color: var(--color-ink-0);
  }

  .db-instances-table__name:hover {
    color: var(--color-accent);
  }

  .db-instances-table__detail {
    color: var(--color-ink-1);
  }

  .db-instances-table__action {
    border: 1px solid var(--color-line-2);
    transition: color 150ms ease, border-color 150ms ease;
  }

  .db-instances-table__restart {
    color: var(--color-accent);
  }

  .db-instances-table__delete {
    color: var(--color-state-danger);
  }

  .db-instances-table__action:hover {
    border-color: var(--color-accent);
  }

  .db-instances-table__delete:hover {
    color: color-mix(in oklab, var(--color-state-danger) 88%, var(--color-ink-0));
    border-color: var(--color-state-danger);
  }

  .db-instances-table__action:disabled {
    color: var(--color-ink-3);
    border-color: var(--color-line);
  }
</style>
