<script lang="ts">
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import type { Snippet } from 'svelte';
	import { t } from '$lib/i18n/ns/drover';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import type { Cluster } from '$lib/types/cluster';
	import type { TableView } from '$lib/utils/tableView.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import StatusChip from '$lib/components/ui/StatusChip.svelte';
	import SelectionCheckbox from '$lib/components/ui/SelectionCheckbox.svelte';
 import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
 import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';

	let {
		clusters,
		view,
		placeholder,
		deleting,
		selectedIds = new Set<string>(),
		selectableIds = new Set<string>(),
		selectionDisabled = false,
		onToggleSelect = () => {},
		onToggleAll = () => {},
		onDelete = async () => {},
		onNavigate,
		highlightId = null,
	}: {
		clusters: Cluster[];
		view: TableView<Cluster>;
		placeholder?: Snippet;
		deleting: string | null;
		selectedIds?: ReadonlySet<string>;
		selectableIds?: ReadonlySet<string>;
		selectionDisabled?: boolean;
		onToggleSelect?: (id: string) => void;
		onToggleAll?: () => void;
		onDelete?: (id: string, name: string) => Promise<void>;
		onNavigate: (id: string) => void;
		/** The just-created cluster; only its delete control carries the tutorial anchor. */
		highlightId?: string | null;
	} = $props();
	const selectableCount = $derived(selectableIds.size);
	const selectedSelectableCount = $derived([...selectableIds].filter((id) => selectedIds.has(id)).length);
	const allSelected = $derived(selectableCount > 0 && selectedSelectableCount === selectableCount);
	const indeterminate = $derived(selectedSelectableCount > 0 && !allSelected);
</script>

<ResponsiveTable>
 {#snippet cards()}
  {#if clusters.length === 0 && !!placeholder}<div class="col-span-full">{@render placeholder()}</div>{/if}
  <div class="responsive-card-toolbar text-sm"><SelectionCheckbox checked={allSelected} indeterminate={indeterminate} disabled={selectionDisabled} ariaLabel={t('overview.table.selectAllClusters')} onclick={onToggleAll} /><span>{t('overview.table.selectAll')}</span><span aria-live="polite">{t('overview.table.selectedCount', { count: selectedSelectableCount })}</span></div>
  {#each clusters as c (c.id)}
   <CompactResourceCard selected={selectedIds.has(c.id)}>
    <div class="flex items-start gap-2"><SelectionCheckbox checked={selectedIds.has(c.id)} disabled={selectionDisabled || !selectableIds.has(c.id)} ariaLabel={t('overview.table.selectCluster', { name: c.name })} onclick={() => onToggleSelect(c.id)} /><button onclick={() => onNavigate(c.id)} class="min-w-0 break-all text-left font-medium">{c.name}</button><StatusChip status={c.status} /></div>
    <p class="text-xs text-ink-2">{t('overview.table.master')}: {c.master_count} · {t('overview.table.worker')}: {c.node_count}</p>
    <p class="text-xs font-mono break-all">{c.api_address ?? t('overview.notAvailable')}</p>
    {#snippet details()}<p class="text-xs break-all">{c.id}</p><p class="text-xs">{t('overview.table.createdAt')}: {c.created_at?.slice(0, 10) ?? t('overview.notAvailable')}</p>{/snippet}
    {#snippet actions()}<button data-tour={highlightId === c.id ? 'containers-clusters-delete' : undefined} onclick={() => onDelete(c.id, c.name)} disabled={deleting === c.id || selectionDisabled} class="k3s-table__delete text-xs disabled:opacity-40">{#if deleting === c.id}<LoadingState variant="control" label={t('overview.table.deleting')} />{:else}{t('overview.table.delete')}{/if}</button>{/snippet}
   </CompactResourceCard>
  {/each}
 {/snippet}
<div class="overflow-x-auto">
	<table class="w-full text-sm">
		<thead>
			<tr class="k3s-table__head text-xs uppercase tracking-wide">
				<th class="text-left py-3 pr-3"><div class="inline-flex items-center gap-2"><SelectionCheckbox checked={allSelected} indeterminate={indeterminate} disabled={selectionDisabled} ariaLabel={t('overview.table.selectAllClusters')} onclick={onToggleAll} /><span>{t('overview.table.selectAll')}</span><span class="k3s-table__selection-count normal-case" aria-live="polite">{t('overview.table.selectedCount', { count: selectedSelectableCount })}</span></div></th>
				<TableColumnHeader class="text-left py-3 pr-6" {view} columnKey="name" />
				<TableColumnHeader class="text-left py-3 pr-6" {view} columnKey="status" />
				<TableColumnHeader class="text-left py-3 pr-6" {view} columnKey="master_count" />
				<TableColumnHeader class="text-left py-3 pr-6" {view} columnKey="node_count" />
				<TableColumnHeader class="text-left py-3 pr-6" {view} columnKey="api_address" />
				<TableColumnHeader class="text-left py-3 pr-6" {view} columnKey="created_at" />
				<th class="text-left py-3"></th>
			</tr>
		</thead>
		<tbody>
			{#if clusters.length === 0 && !!placeholder}
				<TablePlaceholderRow colspan={8}>{@render placeholder()}</TablePlaceholderRow>
			{/if}
			{#each clusters as c (c.id)}
				<tr class="resource-selection-surface k3s-table__row transition-colors" data-selected={selectedIds.has(c.id)} in:rowEnter out:rowExit use:rowChanged={c}>
					<td class="py-3 pr-3"><SelectionCheckbox checked={selectedIds.has(c.id)} disabled={selectionDisabled || !selectableIds.has(c.id)} ariaLabel={t('overview.table.selectCluster', { name: c.name })} onclick={() => onToggleSelect(c.id)} /></td>
					<td class="py-3 pr-6"><button onclick={() => onNavigate(c.id)} class="k3s-table__name font-medium transition-colors text-left max-md:block max-md:max-w-[66vw] max-md:truncate" title={c.name}>{c.name}</button></td>
					<td class="py-3 pr-6"><StatusChip status={c.status} /></td>
					<td class="k3s-table__meta py-3 pr-6 text-xs">{c.master_count}</td>
					<td class="k3s-table__meta py-3 pr-6 text-xs">{c.node_count}</td>
					<td class="k3s-table__meta py-3 pr-6 text-xs font-mono">{c.api_address ?? t('overview.notAvailable')}</td>
					<td class="k3s-table__meta py-3 pr-6 text-xs">{c.created_at?.slice(0, 10) ?? t('overview.notAvailable')}</td>
					<td class="py-3"><button data-tour={highlightId === c.id ? 'containers-clusters-delete' : undefined} onclick={() => onDelete(c.id, c.name)} disabled={deleting === c.id || selectionDisabled} class="k3s-table__delete text-xs disabled:opacity-40 transition-colors">{#if deleting === c.id}<LoadingState variant="control" label={t('overview.table.deleting')} />{:else}{t('overview.table.delete')}{/if}</button></td>
				</tr>
			{/each}
		</tbody>
	</table>
</div>
</ResponsiveTable>

<style>
	.k3s-table__head {
		border-bottom: 1px solid var(--color-line);
		color: var(--color-ink-2);
	}

	.k3s-table__selection-count,
	.k3s-table__meta {
		color: var(--color-ink-2);
	}

	.k3s-table__row {
		border-bottom: 1px solid color-mix(in oklab, var(--color-line), transparent 45%);
	}

	.k3s-table__row:hover {
		background-color: color-mix(in oklab, var(--color-surface-sunken), transparent 45%);
	}

	.k3s-table__row[data-selected='true'] {
		background-color: var(--accent-soft);
	}

	.k3s-table__name {
		color: var(--color-ink-0);
	}

	.k3s-table__name:hover {
		color: var(--color-accent);
	}

	.k3s-table__delete {
		color: var(--color-state-danger);
	}

	.k3s-table__delete:hover {
		color: color-mix(in oklab, var(--color-state-danger) 88%, var(--color-ink-0));
	}
</style>
