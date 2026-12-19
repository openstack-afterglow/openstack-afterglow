<script lang="ts">
  import { t } from '$lib/i18n/ns/containers-shell';
  import type { Snippet } from 'svelte';
  import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
  import { t as tc } from '$lib/i18n/ns/common';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import StatusChip from '$lib/components/ui/StatusChip.svelte';
  import SelectionCheckbox from '$lib/components/ui/SelectionCheckbox.svelte';
  import type { ZunContainer } from '$lib/types/zunContainer';
 import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
 import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
  import type { TableView } from '$lib/utils/tableView.svelte';
  import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
  import TableViewControls from '$lib/components/ui/TableViewControls.svelte';

  interface Props {
    containers: ZunContainer[];
    view: TableView<ZunContainer>;
    placeholder?: Snippet;
    actionTarget?: string | null;
    selectedIds?: ReadonlySet<string>;
    selectableIds?: ReadonlySet<string>;
    selectionDisabled?: boolean;
    onToggleSelect?: (id: string) => void;
    onToggleAll?: () => void;
    onStart?: (id: string) => Promise<void>;
    onStop?: (id: string) => Promise<void>;
    onDelete?: (id: string, name: string) => Promise<void>;
    onOpen?: (id: string) => void;
    highlightName?: string | null;
  }
  let {
    containers,
    view,
    placeholder,
    actionTarget = null,
    selectedIds = new Set<string>(),
    selectableIds = new Set<string>(),
    selectionDisabled = false,
    highlightName = null,
    onToggleSelect = () => {},
    onToggleAll = () => {},
    onStart = async () => {},
    onStop = async () => {},
    onDelete = async () => {},
  onOpen = () => {},
  }: Props = $props();
  const selectedCount = $derived(selectedIds.size);
  const selectableCount = $derived(selectableIds.size);
  const selectedSelectableCount = $derived([...selectableIds].filter((id) => selectedIds.has(id)).length);
  const allSelected = $derived(selectableCount > 0 && selectedSelectableCount === selectableCount);
  const indeterminate = $derived(selectedSelectableCount > 0 && !allSelected);
</script>

{#snippet tableState()}
	{#if placeholder}
		{@render placeholder()}
	{:else if containers.length === 0}
	<div class="containers-table__empty text-center py-20">
	<p class="text-lg mb-2">{t('instances.empty.title')}</p>
	<p class="text-sm">{t('instances.empty.description')}</p>
	</div>
	{:else if view.rows.length === 0}
	<p role="status" class="text-sm text-ink-2 py-6">{tc('table.noMatches')}</p>
	{/if}
{/snippet}

<TableViewControls {view} />
 <ResponsiveTable>
  {#snippet cards()}
  	{#if view.rows.length === 0}<div class="col-span-full">{@render tableState()}</div>{/if}
   <div class="responsive-card-toolbar flex flex-wrap items-center gap-2 text-sm"><SelectionCheckbox checked={allSelected} indeterminate={indeterminate} disabled={selectionDisabled} ariaLabel={t('instances.selection.allAria')} onclick={onToggleAll} /><span>{t('instances.selection.all')}</span><span aria-live="polite">{t('instances.selection.count', { count: selectedSelectableCount })}</span></div>
   {#each view.rows as c (c.uuid)}
    {@const selectable = selectableIds.has(c.uuid)}
    <CompactResourceCard selected={selectedIds.has(c.uuid)}>
     <div class="flex items-start gap-2"><SelectionCheckbox checked={selectedIds.has(c.uuid)} disabled={selectionDisabled || !selectable} unavailable={!selectable} ariaLabel={t('instances.selection.itemAria', { name: c.name })} title={!selectable ? t('instances.selection.unavailable') : undefined} onclick={() => onToggleSelect(c.uuid)} /><button onclick={() => onOpen(c.uuid)} class="min-w-0 break-all text-left font-medium">{c.name}</button><StatusChip status={c.status} /></div>
     <p class="text-xs text-ink-2">{t('instances.fields.cpu')}: {c.cpu ?? '-'} · {t('instances.fields.memory')}: {c.memory ?? '-'}</p>
     <p class="text-xs font-mono break-all">{c.image ?? '-'}</p>
     {#snippet details()}<p class="text-xs break-all">{c.uuid}</p><p class="text-xs">{t('instances.fields.createdAt')}: {c.created_at?.slice(0, 10) ?? '-'}</p>{/snippet}
     {#snippet actions()}
      {#if actionTarget === c.uuid}<LoadingState variant="control" label={tc('state.processing')} class="text-xs" />{/if}
      {#if c.status === 'Running'}<button onclick={() => onStop(c.uuid)} disabled={actionTarget === c.uuid} class="containers-table__stop text-xs disabled:opacity-40">{t('instances.actions.stop')}</button>{:else if c.status === 'Stopped' || c.status === 'Created'}<button onclick={() => onStart(c.uuid)} disabled={actionTarget === c.uuid} class="containers-table__start text-xs disabled:opacity-40">{t('instances.actions.start')}</button>{/if}
      <button data-tour={highlightName === c.name ? 'containers-delete' : undefined} onclick={() => onDelete(c.uuid, c.name)} disabled={actionTarget === c.uuid} class="containers-table__delete text-xs disabled:opacity-40">{t('instances.actions.delete')}</button>
     {/snippet}
    </CompactResourceCard>
   {/each}
  {/snippet}
  <div class="overflow-x-auto">
    <table class="w-full text-sm">
      <thead>
        <tr class="containers-table__head text-xs uppercase tracking-wide">
          <th class="text-left py-3 pr-3">
            <div class="inline-flex items-center gap-2"><SelectionCheckbox checked={allSelected} indeterminate={indeterminate} disabled={selectionDisabled} ariaLabel={t('instances.selection.allAria')} onclick={onToggleAll} /><span>{t('instances.selection.all')}</span><span class="containers-table__selection-count normal-case" aria-live="polite">{t('instances.selection.count', { count: selectedSelectableCount })}</span></div>
          </th>
          {#each view.columns as column (column.key)}
            <TableColumnHeader {view} columnKey={column.key} />
          {/each}
          <th class="text-left py-3"></th>
        </tr>
      </thead>
      <tbody>
        {#if view.rows.length === 0}
        	<TablePlaceholderRow colspan={view.columns.length + 2}>{@render tableState()}</TablePlaceholderRow>
        {/if}
        {#each view.rows as c (c.uuid)}
          {@const selectable = selectableIds.has(c.uuid)}
          <tr class="resource-selection-surface containers-table__row transition-colors" data-selected={selectedIds.has(c.uuid)}>
            <td class="py-3 pr-3">
              <SelectionCheckbox checked={selectedIds.has(c.uuid)} disabled={selectionDisabled || !selectable} unavailable={!selectable} ariaLabel={t('instances.selection.itemAria', { name: c.name })} title={!selectable ? t('instances.selection.unavailable') : undefined} onclick={() => onToggleSelect(c.uuid)} />
            </td>
            <td class="py-3 pr-6">
              <button onclick={() => onOpen(c.uuid)} class="containers-table__name font-medium transition-colors text-left max-md:block max-md:max-w-[66vw] max-md:truncate" title={c.name}>{c.name}</button>
            </td>
            <td class="py-3 pr-6"><StatusChip status={c.status} /></td>
            <td class="containers-table__meta py-3 pr-6 text-xs font-mono">{c.image ?? '-'}</td>
            <td class="containers-table__meta py-3 pr-6 text-xs">{c.cpu ?? '-'}</td>
            <td class="containers-table__meta py-3 pr-6 text-xs">{c.memory ?? '-'}</td>
            <td class="containers-table__meta py-3 pr-6 text-xs">{c.created_at?.slice(0, 10) ?? '-'}</td>
            <td class="py-3">
              <div class="flex items-center gap-2">
                {#if actionTarget === c.uuid}<LoadingState variant="control" label={tc('state.processing')} class="text-xs" />{/if}
                {#if c.status === 'Running'}
                  <button onclick={() => onStop(c.uuid)} disabled={actionTarget === c.uuid} class="containers-table__action containers-table__stop text-xs disabled:opacity-40 transition-colors">{t('instances.actions.stop')}</button>
                {:else if c.status === 'Stopped' || c.status === 'Created'}
                  <button onclick={() => onStart(c.uuid)} disabled={actionTarget === c.uuid} class="containers-table__action containers-table__start text-xs disabled:opacity-40 transition-colors">{t('instances.actions.start')}</button>
                {/if}
                <button data-tour={highlightName === c.name ? 'containers-delete' : undefined} onclick={() => onDelete(c.uuid, c.name)} disabled={actionTarget === c.uuid} class="containers-table__action containers-table__delete text-xs disabled:opacity-40 transition-colors">{t('instances.actions.delete')}</button>
              </div>
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
 </ResponsiveTable>


<style>
  .containers-table__empty,
  .containers-table__selection-count,
  .containers-table__meta {
    color: var(--color-ink-2);
  }

  .containers-table__head {
    border-bottom: 1px solid var(--color-line);
    color: var(--color-ink-2);
  }

  .containers-table__row {
    border-bottom: 1px solid color-mix(in oklab, var(--color-line), transparent 45%);
  }

  .containers-table__row:hover {
    background-color: color-mix(in oklab, var(--color-surface-sunken), transparent 45%);
  }

  .containers-table__row[data-selected='true'] {
    background-color: var(--accent-soft);
  }

  .containers-table__name {
    color: var(--color-ink-0);
  }

  .containers-table__name:hover {
    color: var(--color-accent);
  }

  .containers-table__stop {
    color: var(--color-state-warning-text);
  }

  .containers-table__stop:hover {
    color: color-mix(in oklab, var(--color-state-warning-text) 82%, var(--color-ink-0));
  }

  .containers-table__start {
    color: var(--color-state-success-text);
  }

  .containers-table__start:hover {
    color: color-mix(in oklab, var(--color-state-success-text) 82%, var(--color-ink-0));
  }

  .containers-table__delete {
    color: var(--color-state-danger-text);
  }

  .containers-table__delete:hover {
    color: color-mix(in oklab, var(--color-state-danger-text) 82%, var(--color-ink-0));
  }
</style>
