<script lang="ts">
 import { t as storageCommonT } from '$lib/i18n/ns/common';
 import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
 import type { Snippet } from 'svelte';
 import type { TableView } from '$lib/utils/tableView.svelte';
 import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
 import { t } from '$lib/i18n/ns/file-storage';
 import { ResponsiveTable, CompactResourceCard, Button } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
 import type { ShareSnapshot } from '$lib/types/fileStorage'; import StatusChip from '$lib/components/ui/StatusChip.svelte'; import SelectionCheckbox from '$lib/components/ui/SelectionCheckbox.svelte';
 let { placeholder, view, snapshots, deleting, onDelete, selectedIds, selectableIds, selectionDisabled, onToggleSelect, onToggleAll }: { placeholder?: Snippet; view: TableView<ShareSnapshot>; snapshots: ShareSnapshot[]; deleting: string | null; onDelete: (id: string, name: string) => Promise<void>; selectedIds: ReadonlySet<string>; selectableIds: ReadonlySet<string>; selectionDisabled: boolean; onToggleSelect: (id: string) => void; onToggleAll: () => void; } = $props();
 const selectedCount = $derived([...selectedIds].filter((id) => selectableIds.has(id)).length);
</script>

{#snippet tableState()}
	{#if placeholder}
		{@render placeholder()}
	{:else}
		<p role="status" class="py-4 text-sm text-ink-2">{storageCommonT('table.noMatches')}</p>
	{/if}
{/snippet}
<ResponsiveTable>
 {#snippet cards()}
  {#if view.rows.length === 0}<div class="col-span-full">{@render tableState()}</div>{/if}
  <div class="responsive-card-toolbar"><label class="flex items-center gap-2 text-xs text-ink-2"><SelectionCheckbox checked={selectableIds.size > 0 && selectedCount === selectableIds.size} indeterminate={selectedCount > 0 && selectedCount < selectableIds.size} disabled={selectionDisabled || selectableIds.size === 0} onclick={onToggleAll} ariaLabel={t('snapshotTable.selectAll')} />{t('snapshotTable.selectAll')}</label></div>
  {#each snapshots as snap (snap.id)}
   <CompactResourceCard selected={selectedIds.has(snap.id)}>
    <div class="flex items-center gap-2"><SelectionCheckbox checked={selectedIds.has(snap.id)} disabled={selectionDisabled} onclick={() => onToggleSelect(snap.id)} ariaLabel={t('snapshotTable.select', { name: snap.name || snap.id })} /><strong class="min-w-0 flex-1 break-all">{snap.name || snap.id.slice(0, 8)}</strong><StatusChip status={snap.status} /></div>
    <p class="text-xs text-ink-2">{t('snapshotTable.size')}: {snap.size > 0 ? `${snap.size} GB` : '-'}</p>
    {#snippet details()}<dl><div><dt>ID</dt><dd class="font-mono break-all">{snap.id}</dd></div><div><dt>{t('snapshotTable.storageId')}</dt><dd class="font-mono break-all">{snap.share_id}</dd></div><div><dt>{t('snapshotTable.description')}</dt><dd>{snap.description || '-'}</dd></div><div><dt>{t('snapshotTable.createdAt')}</dt><dd>{snap.created_at ? snap.created_at.split('T')[0] : '-'}</dd></div></dl>{/snippet}
    {#snippet actions()}<Button variant="danger-outline" size="sm" onclick={() => onDelete(snap.id, snap.name)} disabled={deleting === snap.id}>{#if deleting === snap.id}<LoadingState variant="control" label="" />{/if}{deleting === snap.id ? t('snapshotTable.deleting') : t('snapshotTable.delete')}</Button>{/snippet}
   </CompactResourceCard>
  {/each}
 {/snippet}
<div class="overflow-x-auto"><table class="w-full text-sm"><thead><tr class="border-b border-line text-ink-2 text-xs uppercase tracking-wide"><th class="text-left py-3 pr-3"><SelectionCheckbox checked={selectableIds.size > 0 && selectedCount === selectableIds.size} indeterminate={selectedCount > 0 && selectedCount < selectableIds.size} disabled={selectionDisabled || selectableIds.size === 0} onclick={onToggleAll} ariaLabel={t('snapshotTable.selectAll')} /></th><TableColumnHeader {view} columnKey="name" /><TableColumnHeader {view} columnKey="status" /><TableColumnHeader {view} columnKey="size" /><TableColumnHeader {view} columnKey="storage" /><TableColumnHeader {view} columnKey="description" /><TableColumnHeader {view} columnKey="created" /><th class="text-right py-3">{t('snapshotTable.actions')}</th></tr></thead><tbody class="motion-stagger">
	{#if view.rows.length === 0}
		<TablePlaceholderRow colspan={8}>{@render tableState()}</TablePlaceholderRow>
	{/if}
{#each snapshots as snap (snap.id)}<tr class="resource-selection-surface border-b border-line/50 hover:bg-surface-sunken/30 transition-colors" data-selected={selectedIds.has(snap.id)}><td class="py-3 pr-3"><SelectionCheckbox checked={selectedIds.has(snap.id)} disabled={selectionDisabled} onclick={() => onToggleSelect(snap.id)} ariaLabel={t('snapshotTable.select', { name: snap.name || snap.id })} /></td><td class="py-3 pr-6 font-medium text-ink-0"><span class="max-md:block max-md:max-w-[66vw] max-md:truncate" title={snap.name || snap.id}>{snap.name || snap.id.slice(0, 8)}</span></td><td class="py-3 pr-6"><StatusChip status={snap.status} /></td><td class="py-3 pr-4 text-ink-2 text-xs">{snap.size > 0 ? `${snap.size} GB` : '-'}</td><td class="py-3 pr-6 font-mono text-xs text-ink-2">{snap.share_id.slice(0, 12)}...</td><td class="py-3 pr-6 text-xs text-ink-2">{snap.description || '-'}</td><td class="py-3 pr-6 text-xs text-ink-2">{snap.created_at ? snap.created_at.split('T')[0] : '-'}</td><td class="py-3 text-right"><button onclick={() => onDelete(snap.id, snap.name)} disabled={deleting === snap.id} class="inline-flex items-center gap-1.5 text-red-400 hover:text-red-300 disabled:text-ink-3 text-xs px-2 py-1 rounded border border-red-900 hover:border-red-700 disabled:border-line-2 transition-colors">{#if deleting === snap.id}<LoadingState variant="control" label="" />{/if}{deleting === snap.id ? t('snapshotTable.deleting') : t('snapshotTable.delete')}</button></td></tr>{/each}</tbody></table></div>
</ResponsiveTable>
