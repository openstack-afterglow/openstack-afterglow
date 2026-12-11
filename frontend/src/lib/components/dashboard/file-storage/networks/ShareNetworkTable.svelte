<script lang="ts">
 import { t as storageCommonT } from '$lib/i18n/ns/common';
 import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
 import type { Snippet } from 'svelte';
 import type { TableView } from '$lib/utils/tableView.svelte';
 import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
 import { t } from '$lib/i18n/ns/file-storage';
 import { ResponsiveTable, CompactResourceCard } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
 import StatusChip from '$lib/components/ui/StatusChip.svelte'; import Button from '$lib/components/ui/Button.svelte'; import type { ShareNetwork } from '$lib/types/shareNetwork'; import SelectionCheckbox from '$lib/components/ui/SelectionCheckbox.svelte';
 let { placeholder, view, networks, deleting, onDelete, selectedIds, selectableIds, selectionDisabled, onToggleSelect, onToggleAll }: { placeholder?: Snippet; view: TableView<ShareNetwork>; networks: ShareNetwork[]; deleting: string | null; onDelete: (id: string, name: string) => Promise<void>; selectedIds: ReadonlySet<string>; selectableIds: ReadonlySet<string>; selectionDisabled: boolean; onToggleSelect: (id: string) => void; onToggleAll: () => void; } = $props(); const selectedCount = $derived([...selectedIds].filter((id) => selectableIds.has(id)).length);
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
  <div class="responsive-card-toolbar"><label class="flex items-center gap-2 text-xs text-ink-2"><SelectionCheckbox checked={selectableIds.size > 0 && selectedCount === selectableIds.size} indeterminate={selectedCount > 0 && selectedCount < selectableIds.size} disabled={selectionDisabled || selectableIds.size === 0} onclick={onToggleAll} ariaLabel={t('networkTable.selectAll')} />{t('networkTable.selectAll')}</label></div>
  {#each networks as net (net.id)}
   <CompactResourceCard selected={selectedIds.has(net.id)}>
    <div class="flex items-center gap-2"><SelectionCheckbox checked={selectedIds.has(net.id)} disabled={selectionDisabled} onclick={() => onToggleSelect(net.id)} ariaLabel={t('networkTable.select', { name: net.name || net.id })} /><strong class="min-w-0 flex-1 break-all">{net.name || net.id.slice(0, 8)}</strong><StatusChip status={net.status || null} /></div>
    {#snippet details()}<dl><div><dt>ID</dt><dd class="font-mono break-all">{net.id}</dd></div><div><dt>{t('networkTable.networkId')}</dt><dd class="font-mono break-all">{net.neutron_net_id || '-'}</dd></div><div><dt>{t('networkTable.subnetId')}</dt><dd class="font-mono break-all">{net.neutron_subnet_id || '-'}</dd></div><div><dt>{t('networkTable.createdAt')}</dt><dd>{net.created_at ? net.created_at.split('T')[0] : '-'}</dd></div></dl>{#if net.description}<p class="mt-2 whitespace-pre-wrap break-words">{net.description}</p>{/if}{/snippet}
    {#snippet actions()}<Button variant="danger-outline" size="sm" disabled={deleting === net.id} onclick={() => onDelete(net.id, net.name)}>{#if deleting === net.id}<LoadingState variant="control" label="" />{/if}{deleting === net.id ? t('networkTable.deleting') : t('networkTable.delete')}</Button>{/snippet}
   </CompactResourceCard>
  {/each}
 {/snippet}
<div class="overflow-x-auto"><table class="w-full text-sm"><thead><tr class="border-b border-line text-ink-2 text-xs uppercase tracking-wide"><th class="text-left py-3 pr-3"><SelectionCheckbox checked={selectableIds.size > 0 && selectedCount === selectableIds.size} indeterminate={selectedCount > 0 && selectedCount < selectableIds.size} disabled={selectionDisabled || selectableIds.size === 0} onclick={onToggleAll} ariaLabel={t('networkTable.selectAll')} /></th><TableColumnHeader {view} columnKey="name" /><TableColumnHeader {view} columnKey="status" /><TableColumnHeader {view} columnKey="network" /><TableColumnHeader {view} columnKey="subnet" /><TableColumnHeader {view} columnKey="created" /><th class="text-right py-3">{t('networkTable.actions')}</th></tr></thead><tbody class="motion-stagger">
	{#if view.rows.length === 0}
		<TablePlaceholderRow colspan={7}>{@render tableState()}</TablePlaceholderRow>
	{/if}
{#each networks as net (net.id)}<tr class="resource-selection-surface border-b border-line/50 hover:bg-surface-sunken/30 transition-colors" data-selected={selectedIds.has(net.id)}><td class="py-3 pr-3"><SelectionCheckbox checked={selectedIds.has(net.id)} disabled={selectionDisabled} onclick={() => onToggleSelect(net.id)} ariaLabel={t('networkTable.select', { name: net.name || net.id })} /></td><td class="py-3 pr-6 font-medium text-ink-0">{#if net.name}<span>{net.name}</span>{:else}<span class="font-mono text-xs text-ink-2">{net.id.slice(0, 8)}</span>{/if}{#if net.description}<div class="text-xs text-ink-2">{net.description}</div>{/if}</td><td class="py-3 pr-6"><StatusChip status={net.status || null} /></td><td class="py-3 pr-6 font-mono text-xs text-ink-2">{net.neutron_net_id?.slice(0, 20) ?? '-'}...</td><td class="py-3 pr-6 font-mono text-xs text-ink-2">{net.neutron_subnet_id?.slice(0, 20) ?? '-'}...</td><td class="py-3 pr-6 text-xs text-ink-2">{net.created_at ? net.created_at.split('T')[0] : '-'}</td><td class="py-3 text-right"><Button variant="danger-outline" size="xs" disabled={deleting === net.id} onclick={() => onDelete(net.id, net.name)}>{#if deleting === net.id}<LoadingState variant="control" label="" />{/if}{deleting === net.id ? t('networkTable.deleting') : t('networkTable.delete')}</Button></td></tr>{/each}</tbody></table></div>
</ResponsiveTable>
