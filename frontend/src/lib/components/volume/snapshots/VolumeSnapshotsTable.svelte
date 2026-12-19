<script lang="ts">
 import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
 import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
 import type { Snippet } from 'svelte';
 import { t as storageCommonT } from '$lib/i18n/ns/common';
 import type { TableView } from '$lib/utils/tableView.svelte';
 import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
  import type { VolumeSnapshot } from '$lib/types/volume';
  import { formatStorage } from '$lib/utils/format';
  import StatusChip from '$lib/components/ui/StatusChip.svelte';
  import SelectionCheckbox from '$lib/components/ui/SelectionCheckbox.svelte';
  import { t } from '$lib/i18n/ns/volume';
  import { intlLocale } from '$lib/i18n/runtime.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
  import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
  import Button from '$lib/components/ui/Button.svelte';
  import { recoveryOrigin, recoveryCreator } from '../recoveryPoints';

  let { placeholder, view, snapshots, deleting, highlightId = null, currentUserId = null, creatorNames = {}, selectedIds, selectableIds, selectionDisabled, onToggleSelect, onToggleAll, onDelete }: {
    currentUserId?: string | null; creatorNames?: Record<string, string>;
    placeholder?: Snippet;
    view: TableView<VolumeSnapshot>; snapshots: VolumeSnapshot[]; deleting: string | null; highlightId?: string | null; selectedIds: ReadonlySet<string>;
    selectableIds: ReadonlySet<string>; selectionDisabled: boolean;
    onToggleSelect: (id: string) => void; onToggleAll: () => void;
    onDelete: (id: string, name: string) => Promise<void>;
  } = $props();
  const selectedSelectableCount = $derived([...selectedIds].filter((id) => selectableIds.has(id)).length);
  // Tutorial delete anchor: only the snapshot the tour created, once Cinder allows deleting it.
  const tourDeleteId = $derived(snapshots.find((snap) => snap.id === highlightId && (snap.status === 'available' || snap.status === 'error'))?.id ?? null);
</script>

{#snippet tableState()}
	{#if placeholder}
		{@render placeholder()}
	{:else if !Object.values(view.filters).some((values) => values.length > 0)}
		<p role="status" class="py-4 text-sm text-ink-2">{t('snapshotListTable.empty')}</p>
	{:else}
		<p role="status" class="py-4 text-sm text-ink-2">{storageCommonT('table.noMatches')}</p>
	{/if}
{/snippet}

<ResponsiveTable>
  {#snippet cards()}
   {#if snapshots.length === 0}<div class="col-span-full">{@render tableState()}</div>{/if}
    <div class="responsive-card-toolbar">
      <SelectionCheckbox checked={selectableIds.size > 0 && selectedSelectableCount === selectableIds.size} indeterminate={selectedSelectableCount > 0 && selectedSelectableCount < selectableIds.size} disabled={selectionDisabled || selectableIds.size === 0} onclick={onToggleAll} ariaLabel={t('snapshotsTable.selectAll')} />
      <span class="text-xs text-ink-2">{t('snapshotsTable.selectAll')}</span>
    </div>
    {#each snapshots as snap (snap.id)}
      <CompactResourceCard selected={selectedIds.has(snap.id)}>
        <div class="flex items-start gap-2 min-w-0">
          <SelectionCheckbox checked={selectedIds.has(snap.id)} disabled={selectionDisabled} onclick={() => onToggleSelect(snap.id)} ariaLabel={t('snapshotsTable.selectSnapshot', { name: snap.name || snap.id })} />
          <span class="min-w-0 flex-1 font-medium break-all">{snap.name || snap.id.slice(0, 8)}</span>
          <StatusChip status={snap.status} />
        </div>
        <dl>
          <div><dt>{t('snapshotsTable.size')}</dt><dd>{formatStorage(snap.size)}</dd></div>
          <div><dt>{t('snapshotGroups.methodLabel')}</dt><dd>{t('snapshotGroups.method')}</dd></div>
          <div><dt>{t('backupGroups.origin')}</dt><dd>{recoveryOrigin(snap)}</dd></div>
          <div><dt>{t('backupGroups.creator')}</dt><dd>{recoveryCreator(snap, currentUserId, creatorNames)}</dd></div>
          <div class="col-span-2"><dt>{t('snapshotsTable.createdAt')}</dt><dd>{snap.created_at ? new Date(snap.created_at).toLocaleString(intlLocale()) : t('snapshotsTable.missingValue')}</dd></div>
        </dl>
        {#snippet details()}
          <p class="font-mono break-all">{snap.id}</p>
          <dl>
            <div><dt>{t('snapshotsTable.volumeId')}</dt><dd class="font-mono break-all">{snap.volume_id}</dd></div>
            <div><dt>{t('snapshotsTable.createdAt')}</dt><dd>{snap.created_at ? new Date(snap.created_at).toLocaleDateString(intlLocale()) : t('snapshotsTable.missingValue')}</dd></div>
            <div class="col-span-2"><dt>{t('snapshotsTable.description')}</dt><dd class="whitespace-pre-wrap">{snap.description || t('snapshotsTable.missingValue')}</dd></div>
          </dl>
        {/snippet}
        {#snippet actions()}
          <Button variant="danger-outline" size="sm" onclick={() => onDelete(snap.id, snap.name)} disabled={deleting === snap.id} dataTour={tourDeleteId === snap.id ? 'volume-snapshots-delete' : undefined}>
            {#if deleting === snap.id}<LoadingState variant="control" label="" />{/if}{deleting === snap.id ? t('snapshotsTable.deleting') : t('snapshotsTable.delete')}
          </Button>
        {/snippet}
      </CompactResourceCard>
    {/each}
  {/snippet}
<div class="overflow-x-auto">
  <table class="w-full text-sm">
    <thead>
      <tr class="border-b border-line text-ink-2 text-xs uppercase tracking-wide">
        <th class="text-left py-3 pr-3"><SelectionCheckbox checked={selectableIds.size > 0 && selectedSelectableCount === selectableIds.size} indeterminate={selectedSelectableCount > 0 && selectedSelectableCount < selectableIds.size} disabled={selectionDisabled || selectableIds.size === 0} onclick={onToggleAll} ariaLabel={t('snapshotsTable.selectAll')} /></th>
        <TableColumnHeader {view} columnKey="name" />
        <TableColumnHeader {view} columnKey="status" />
        <TableColumnHeader {view} columnKey="size" />
        <th>{t('backupGroups.origin')}</th><th>{t('snapshotGroups.methodLabel')}</th><th>{t('backupGroups.creator')}</th>
        <TableColumnHeader {view} columnKey="created" />
        <th class="text-right py-3">{t('snapshotsTable.actions')}</th>
      </tr>
    </thead>
    <tbody class="motion-stagger">
      {#if snapshots.length === 0}
        <TablePlaceholderRow colspan={8}>{@render tableState()}</TablePlaceholderRow>
      {/if}
      {#each snapshots as snap (snap.id)}
        <tr class="resource-selection-surface border-b border-line/50 hover:bg-surface-sunken/50 transition-colors" data-selected={selectedIds.has(snap.id)} in:rowEnter out:rowExit use:rowChanged={snap}>
          <td class="py-3 pr-3"><SelectionCheckbox checked={selectedIds.has(snap.id)} disabled={selectionDisabled} onclick={() => onToggleSelect(snap.id)} ariaLabel={t('snapshotsTable.selectSnapshot', { name: snap.name || snap.id })} /></td>
          <td class="py-3 pr-6 font-medium text-ink-0"><span class="max-md:block max-md:max-w-[66vw] max-md:truncate" title={snap.name || snap.id}>{snap.name || snap.id.slice(0, 8)}</span></td>
          <td class="py-3 pr-6"><StatusChip status={snap.status} /></td>
          <td class="py-3 pr-6 text-ink-2">{formatStorage(snap.size)}</td>
          <td class="py-3 pr-6 text-xs">{recoveryOrigin(snap)}</td>
          <td class="py-3 pr-6 text-xs">{t('snapshotGroups.method')}</td>
          <td class="py-3 pr-6 text-xs" title={snap.origin === 'auto' ? undefined : snap.user_id ?? undefined}>{recoveryCreator(snap, currentUserId, creatorNames)}</td>
          <td class="py-3 pr-6 text-ink-2 text-xs tabular-nums">{snap.created_at ? new Date(snap.created_at).toLocaleString(intlLocale()) : t('snapshotsTable.missingValue')}</td>
          <td class="py-3 text-right">
            <button
              data-tour={tourDeleteId === snap.id ? 'volume-snapshots-delete' : undefined}
              onclick={() => onDelete(snap.id, snap.name)}
              disabled={deleting === snap.id}
              class="inline-flex items-center gap-1.5 text-red-400 hover:text-red-300 disabled:text-ink-3 text-xs px-2 py-1 rounded border border-red-900 hover:border-red-700 disabled:border-line-2 transition-colors"
            >
              {#if deleting === snap.id}<LoadingState variant="control" label="" />{/if}{deleting === snap.id ? t('snapshotsTable.deleting') : t('snapshotsTable.delete')}
            </button>
          </td>
        </tr>
      {/each}
    </tbody>
  </table>
</div>
</ResponsiveTable>
