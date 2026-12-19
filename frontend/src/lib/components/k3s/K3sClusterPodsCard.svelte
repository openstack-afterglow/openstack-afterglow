<script lang="ts">
	import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
	import RegexSearch from '$lib/components/ui/RegexSearch.svelte';
	import { t } from '$lib/i18n/ns/drover';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { untrack } from 'svelte';
	import { useK3sClusterDetailController } from '$lib/stores/k3sClusterDetailController.svelte';
	import { k3sPermissions } from '$lib/stores/k3sPermissions';
	import { SectionHeader } from '$lib/components/ui';
	import K3sPodLogOverlay from './K3sPodLogOverlay.svelte';
	import type { PodInfo } from '$lib/types/k3s';
 import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
 import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';

	const s = useK3sClusterDetailController();

	let loading = $state(false);
	let loadError = $state('');
	let viewingLogPod = $state<PodInfo | null>(null);

	const phaseColor: Record<string, string> = {
		Running:   'text-green-400 bg-green-900/30',
		Pending:   'text-yellow-400 bg-yellow-900/30',
		Succeeded: 'text-warm-text bg-surface-selected/30',
		Failed:    'text-red-400 bg-red-900/30',
	};

	$effect(() => {
		const ns = s.selectedNamespace;
		if (!ns) return;
		if (s.podsLoaded) return;
		loading = true;
		loadError = '';
		untrack(() => s.loadPods())
			.catch(() => { loadError = t('pods.loadFailed'); })
			.finally(() => { loading = false; });
	});
	const tableState = s.tableState('pods');
	const viewColumns = $derived<TableColumn<PodInfo>[]>([
		{ key: 'name', label: t('pods.name'), value: row => row.name },
		{ key: 'phase', label: t('pods.status'), value: row => row.phase },
		{ key: 'ready', label: t('pods.ready'), value: row => row.ready },
		{ key: 'restarts', label: t('pods.restarts'), value: row => row.restarts },
		{ key: 'node', label: t('pods.node'), value: row => row.node },
	]);
	const view = createTableView({ rows: () => s.pods, columns: () => viewColumns, search: () => tableState.search, state: tableState.state });
</script>

{#snippet workloadPlaceholder()}
	{#if loading}
		<div class="mt-4 text-sm text-ink-2 text-center py-6"><LoadingState variant="surface" label={t('pods.loading')} /></div>
	{:else if loadError}
		<div class="mt-4 text-sm text-red-400">{loadError}</div>
	{:else if s.pods.length === 0}
		<div class="mt-4 text-sm text-ink-2 text-center py-6">{t('pods.empty')}</div>
	{:else}
		<p role="status" class="py-4 text-sm text-ink-2">{tc('table.noMatches')}</p>
	{/if}
{/snippet}

{#if viewingLogPod}
	<K3sPodLogOverlay pod={viewingLogPod} onClose={() => { viewingLogPod = null; }} />
{/if}

<div class="bg-surface-base border border-line rounded-lg p-5 mb-4">
	<SectionHeader title="Pod" meta={t('pods.count', { count: s.pods.length })} />
	<RegexSearch id="cluster-pods-search" bind:value={tableState.search} />
	<TableViewControls view={view} />

  <ResponsiveTable embedded>
   {#snippet cards()}
    {#if loading || !!loadError || view.rows.length === 0}<div class="col-span-full">{@render workloadPlaceholder()}</div>{/if}
    {#if !loading && !loadError}
    {#each view.rows as pod (pod.name)}
     {@const actioning = s.workloadActioning === `${s.selectedNamespace}:pod:${pod.name}`}
     <CompactResourceCard>
      <div class="flex flex-wrap items-center gap-2"><strong class="text-sm font-mono break-all">{pod.name}</strong><span class="px-1.5 py-0.5 rounded text-xs bg-surface-sunken text-ink-1">{pod.phase || '—'}</span></div>
      <p class="text-xs">{t('pods.ready')}: {pod.ready} · <span class={pod.restarts > 5 ? 'text-state-warning-text' : 'text-ink-2'}>{t('pods.restarts')}: {pod.restarts}</span></p>
      {#snippet details()}<p class="text-xs font-mono break-all">{t('pods.node')}: {pod.node ?? '—'}</p>{/snippet}
      {#snippet actions()}<button onclick={() => { viewingLogPod = pod; }} disabled={!$k3sPermissions.credentials} class="px-2 py-1 rounded text-xs bg-surface-sunken text-ink-2">{t('pods.logs')}</button><button onclick={() => s.removePod(pod.name)} disabled={!$k3sPermissions.workloads || !!s.workloadActioning} class="px-2 py-1 rounded text-xs bg-surface-sunken text-state-danger-text disabled:opacity-40">{#if actioning}<LoadingState variant="control" label={t('pods.deleting')} />{:else}{t('pods.delete')}{/if}</button>{/snippet}
     </CompactResourceCard>
    {/each}
    {/if}
   {/snippet}
		<div class="mt-4 overflow-x-auto">
			<table class="w-full text-xs">
				<thead>
					<tr class="border-b border-line">
						<TableColumnHeader class="text-left pb-2 text-xs tracking-wide text-ink-2 font-medium" view={view} columnKey="name" />
						<TableColumnHeader class="text-left pb-2 text-xs tracking-wide text-ink-2 font-medium" view={view} columnKey="phase" />
						<TableColumnHeader class="text-left pb-2 text-xs tracking-wide text-ink-2 font-medium" view={view} columnKey="ready" />
						<TableColumnHeader class="text-left pb-2 text-xs tracking-wide text-ink-2 font-medium" view={view} columnKey="restarts" />
						<TableColumnHeader class="text-left pb-2 text-xs tracking-wide text-ink-2 font-medium" view={view} columnKey="node" />
						<th class="pb-2"></th>
					</tr>
				</thead>
				<tbody>
					{#if loading || !!loadError || view.rows.length === 0}
						<TablePlaceholderRow colspan={6}>{@render workloadPlaceholder()}</TablePlaceholderRow>
					{/if}
					{#if !loading && !loadError}
					{#each view.rows as pod}
						{@const actioning = s.workloadActioning === `${s.selectedNamespace}:pod:${pod.name}`}
						{@const pColor = phaseColor[pod.phase] ?? 'text-ink-2 bg-surface-sunken/50'}
						<tr class="border-b border-line/50 hover:bg-surface-sunken/30 transition-colors">
							<td class="py-2.5 text-ink-0 font-mono max-w-[200px] truncate">{pod.name}</td>
							<td class="py-2.5">
								<span class="px-1.5 py-0.5 rounded text-xs font-medium {pColor}">{pod.phase || '—'}</span>
							</td>
							<td class="py-2.5 tabular-nums text-ink-2">{pod.ready}</td>
							<td class="py-2.5 tabular-nums {pod.restarts > 5 ? 'text-yellow-400' : 'text-ink-2'}">{pod.restarts}</td>
							<td class="py-2.5 text-ink-2 font-mono text-xs">{pod.node ?? '—'}</td>
							<td class="py-2.5">
								<div class="flex items-center justify-end gap-1.5">
									<button
										onclick={() => { viewingLogPod = pod; }}
										disabled={!$k3sPermissions.credentials}
										class="px-2 py-1 rounded text-xs bg-surface-sunken text-ink-2 hover:bg-surface-selected transition-colors"
									>{t('pods.logs')}</button>
									<button
										onclick={() => s.removePod(pod.name)}
										disabled={!$k3sPermissions.workloads || !!s.workloadActioning}
										class="px-2 py-1 rounded text-xs bg-red-900/40 text-red-300 hover:bg-red-900/70 disabled:opacity-40 transition-colors"
									>{#if actioning}<LoadingState variant="control" label={t('pods.deleting')} />{:else}{t('pods.delete')}{/if}</button>
								</div>
							</td>
						</tr>
					{/each}
					{/if}
				</tbody>
			</table>
		</div>
  </ResponsiveTable>
</div>
