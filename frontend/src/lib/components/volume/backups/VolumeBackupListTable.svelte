<script lang="ts">
 import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
 import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
 import type { Snippet } from 'svelte';
 import { t as storageCommonT } from '$lib/i18n/ns/common';
 import type { TableView } from '$lib/utils/tableView.svelte';
 import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
 import type { VolumeBackup } from '$lib/types/volume';
 import StatusChip from '$lib/components/ui/StatusChip.svelte';
 import { formatStorage } from '$lib/utils/format';
 import SelectionCheckbox from '$lib/components/ui/SelectionCheckbox.svelte';
 import { t } from '$lib/i18n/ns/volume';
 import { intlLocale } from '$lib/i18n/runtime.svelte';
 import LoadingState from '$lib/components/ui/LoadingState.svelte';
 import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
 import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
 import Button from '$lib/components/ui/Button.svelte';
 import { recoveryOrigin, recoveryCreator } from '../recoveryPoints';
 let { placeholder, view, backups, deletingId, highlightId = null, currentUserId = null, creatorNames = {}, onRestore, onDelete, selectedIds, selectableIds, selectionDisabled, onToggleSelect, onToggleAll }: {
  currentUserId?: string | null; creatorNames?: Record<string, string>;
  placeholder?: Snippet;
  view: TableView<VolumeBackup>; backups: VolumeBackup[]; deletingId: string | null; highlightId?: string | null; onRestore: (b: VolumeBackup) => void; onDelete: (id: string, name: string) => Promise<void>;
  selectedIds: ReadonlySet<string>; selectableIds: ReadonlySet<string>; selectionDisabled: boolean; onToggleSelect: (id: string) => void; onToggleAll: () => void;
 } = $props();
 const selectedCount = $derived([...selectedIds].filter((id) => selectableIds.has(id)).length);
 // Cinder deletes only available/error backups; a real new backup starts as `creating`, so the tutorial anchor waits for it.
 const tourDeleteId = $derived(backups.find((backup) => backup.id === highlightId && (backup.status === 'available' || backup.status === 'error'))?.id ?? null);
</script>

{#snippet tableState()}
	{#if placeholder}
		{@render placeholder()}
	{:else if !Object.values(view.filters).some((values) => values.length > 0)}
		<p role="status" class="py-4 text-sm text-ink-2">{t('backupsPage.emptyTitle')}</p>
	{:else}
		<p role="status" class="py-4 text-sm text-ink-2">{storageCommonT('table.noMatches')}</p>
	{/if}
{/snippet}
<ResponsiveTable>
 {#snippet cards()}
  {#if backups.length === 0}<div class="col-span-full">{@render tableState()}</div>{/if}
  <div class="responsive-card-toolbar">
   <SelectionCheckbox checked={selectableIds.size > 0 && selectedCount === selectableIds.size} indeterminate={selectedCount > 0 && selectedCount < selectableIds.size} disabled={selectionDisabled || selectableIds.size === 0} onclick={onToggleAll} ariaLabel={t('backupListTable.selectAll')} />
   <span class="text-xs text-ink-2">{t('backupListTable.selectAll')}</span>
  </div>
  {#each backups as backup (backup.id)}
   <CompactResourceCard selected={selectedIds.has(backup.id)}>
    <div class="flex items-start gap-2 min-w-0">
     <SelectionCheckbox checked={selectedIds.has(backup.id)} disabled={selectionDisabled} onclick={() => onToggleSelect(backup.id)} ariaLabel={t('backupListTable.selectBackup', { name: backup.name || backup.id })} />
     <span class="min-w-0 flex-1 font-medium break-all">{backup.name || backup.id.slice(0, 8)}</span>
     <StatusChip status={backup.status} />
    </div>
    <dl>
     <div><dt>{t('backupListTable.size')}</dt><dd>{formatStorage(backup.size)}</dd></div>
     <div><dt>{t('backupGroups.method')}</dt><dd>{backup.is_incremental ? t('backupListTable.incremental') : t('backupListTable.full')}</dd></div>
     <div><dt>{t('backupGroups.origin')}</dt><dd>{recoveryOrigin(backup)}</dd></div>
     <div><dt>{t('backupGroups.creator')}</dt><dd>{recoveryCreator(backup, currentUserId, creatorNames)}</dd></div>
     <div class="col-span-2"><dt>{t('backupListTable.createdAt')}</dt><dd>{backup.created_at ? new Date(backup.created_at).toLocaleString(intlLocale()) : t('backupListTable.missingValue')}</dd></div>
    </dl>
    {#snippet details()}
     <p class="font-mono break-all">{backup.id}</p>
     <dl><div><dt>{t('backupListTable.createdAt')}</dt><dd>{backup.created_at ? new Date(backup.created_at).toLocaleDateString(intlLocale()) : t('backupListTable.missingValue')}</dd></div></dl>
    {/snippet}
    {#snippet actions()}
     <Button variant="secondary" size="sm" onclick={() => onRestore(backup)}>{t('backupListTable.restore')}</Button>
     <Button variant="danger-outline" size="sm" onclick={() => onDelete(backup.id, backup.name)} disabled={deletingId === backup.id} dataTour={tourDeleteId === backup.id ? 'volume-backups-delete' : undefined}>{#if deletingId === backup.id}<LoadingState variant="control" label="" />{/if}{deletingId === backup.id ? t('backupListTable.deleting') : t('backupListTable.delete')}</Button>
    {/snippet}
   </CompactResourceCard>
  {/each}
 {/snippet}
<div class="overflow-x-auto"><table class="w-full text-sm"><thead><tr class="border-b border-line text-ink-2 text-xs uppercase tracking-wide">
 <th class="text-left py-3 pr-3"><SelectionCheckbox checked={selectableIds.size > 0 && selectedCount === selectableIds.size} indeterminate={selectedCount > 0 && selectedCount < selectableIds.size} disabled={selectionDisabled || selectableIds.size === 0} onclick={onToggleAll} ariaLabel={t('backupListTable.selectAll')} /></th>
 <TableColumnHeader {view} columnKey="name" /><TableColumnHeader {view} columnKey="status" /><TableColumnHeader {view} columnKey="size" /><th>{t('backupGroups.origin')}</th><th>{t('backupGroups.method')}</th><th>{t('backupGroups.creator')}</th><TableColumnHeader {view} columnKey="created" /><th class="text-right py-3">{t('backupListTable.actions')}</th>
</tr></thead><tbody class="motion-stagger">
	{#if backups.length === 0}
		<TablePlaceholderRow colspan={8}>{@render tableState()}</TablePlaceholderRow>
	{/if}

 {#each backups as backup (backup.id)}
  <tr class="resource-selection-surface border-b border-line/50 hover:bg-surface-sunken/50 transition-colors" data-selected={selectedIds.has(backup.id)} in:rowEnter out:rowExit use:rowChanged={backup}>
   <td class="py-3 pr-3"><SelectionCheckbox checked={selectedIds.has(backup.id)} disabled={selectionDisabled} onclick={() => onToggleSelect(backup.id)} ariaLabel={t('backupListTable.selectBackup', { name: backup.name || backup.id })} /></td>
   <td class="py-3 pr-6 font-medium text-ink-0"><span class="max-md:block max-md:max-w-[66vw] max-md:truncate" title={backup.name || backup.id}>{backup.name || backup.id.slice(0, 8)}</span></td>
   <td class="py-3 pr-6"><StatusChip status={backup.status} /></td><td class="py-3 pr-6 text-ink-2">{formatStorage(backup.size)}</td>
   <td class="py-3 pr-6 text-xs">{recoveryOrigin(backup)}</td>
   <td class="py-3 pr-6"><span class="text-xs {backup.is_incremental ? 'text-warm-text' : 'text-ink-2'}">{backup.is_incremental ? t('backupListTable.incremental') : t('backupListTable.full')}</span></td>
   <td class="py-3 pr-6 text-xs" title={backup.origin === 'auto' ? undefined : backup.user_id ?? undefined}>{recoveryCreator(backup, currentUserId, creatorNames)}</td>
   <td class="py-3 pr-6 text-ink-2 text-xs tabular-nums">{backup.created_at ? new Date(backup.created_at).toLocaleString(intlLocale()) : t('backupListTable.missingValue')}</td>
   <td class="py-3 text-right"><div class="flex items-center justify-end gap-2"><button onclick={() => onRestore(backup)} class="text-warm-text hover:text-warm-text-hover text-xs px-2 py-1 rounded border border-action-warm hover:border-action-warm transition-colors">{t('backupListTable.restore')}</button><button data-tour={tourDeleteId === backup.id ? 'volume-backups-delete' : undefined} onclick={() => onDelete(backup.id, backup.name)} disabled={deletingId === backup.id} class="inline-flex items-center gap-1.5 text-red-400 hover:text-red-300 disabled:text-ink-3 text-xs px-2 py-1 rounded border border-red-900 hover:border-red-700 disabled:border-line-2 transition-colors">{#if deletingId === backup.id}<LoadingState variant="control" label="" />{/if}{deletingId === backup.id ? t('backupListTable.deleting') : t('backupListTable.delete')}</button></div></td>
  </tr>
 {/each}
</tbody></table></div>
</ResponsiveTable>
