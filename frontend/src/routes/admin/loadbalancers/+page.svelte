<script lang="ts">
	import { t as commonT } from '$lib/i18n/ns/common';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { onDestroy, onMount } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { adminInventoryScope } from '$lib/stores/adminInventoryScope';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { api as baseApi, ApiError } from '$lib/api/client';
	import { createAdminInventoryApi } from '$lib/api/adminInventoryScope';
	const api = createAdminInventoryApi(baseApi);
	onDestroy(api.dispose);
	import type { LoadBalancer } from '$lib/types/loadbalancer';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import SlidePanel from '$lib/components/SlidePanel.svelte';
	import LoadBalancerDetailPanel from '$lib/components/LoadBalancerDetailPanel.svelte';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import { createTargetedRefresh } from '$lib/utils/targetedRefresh.svelte';
	import { isPendingLoadBalancer, mergeLoadBalancerStatus } from '$lib/utils/loadBalancerStatus';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { toast } from '$lib/stores/toast';
	import BulkSelectionOverlay from '$lib/components/ui/BulkSelectionOverlay.svelte';
	import SelectionCheckbox from '$lib/components/ui/SelectionCheckbox.svelte';
	import SelectionToolbar from '$lib/components/ui/SelectionToolbar.svelte';
	import { createResourceSelection } from '$lib/utils/resourceSelection.svelte';
	import { executeBulkMutations } from '$lib/utils/bulkActions';
	import { isDroverLoadBalancer } from '$lib/utils/droverLoadBalancer';
	import { t } from '$lib/i18n/ns/admin-network';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import StatusChip from '$lib/components/ui/StatusChip.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
	import RegexSearch from '$lib/components/ui/RegexSearch.svelte';
	import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
	let search = $state('');
	const columns: TableColumn<LoadBalancer>[] = $derived([
		{ key: 'name', label: t('loadbalancersPage.table.nameId'), value: (row) => row.name || row.id },
		{ key: 'project', label: t('loadbalancersPage.table.projectId'), value: (row) => row.project_id },
		{ key: 'vip', label: t('loadbalancersPage.table.vipAddress'), value: (row) => row.vip_address },
		{ key: 'status', label: t('loadbalancersPage.table.provisioningStatus'), value: (row) => row.status },
		{ key: 'operating', label: t('loadbalancersPage.table.operatingStatus'), value: (row) => row.operating_status },
	]);
	const view = createTableView({ locale: intlLocale, rows: () => loadbalancers, columns: () => columns, search: () => search,
		searchable: (row) => [row.id, row.name, row.project_id, row.vip_address, row.status, row.operating_status].filter((value) => value != null).map(String) });
	let viewOwner = '';
	$effect(() => {
		const owner = listOwner;
		if (owner !== viewOwner) { viewOwner = owner; search = ''; view.reset(); }
	});
	let loadbalancers = $state<LoadBalancer[]>([]);
	let loading = $state(true);
	let error = $state('');
	let selectedLbId = $state<string | null>(null);
	let selection = createResourceSelection();
	let busy = $state(false);
	let selectableIds = $derived(new Set(view.rows.filter((lb) => !isDroverLoadBalancer(lb) && !!lb.project_id && lb.project_id === $auth.projectId).map((lb) => lb.id)));
	const selectedCount = $derived([...selectableIds].filter((id) => selection.ids.has(id)).length);
	const allSelected = $derived(selectableIds.size > 0 && selectedCount === selectableIds.size);
	const indeterminate = $derived(selectedCount > 0 && !allSelected);
	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);
	const listOwner = $derived(`${sessionScopeKey($auth)}:${Boolean(token)}:${$adminInventoryScope.revision}`);
	let loadedOwner = $state('');
	let listVersion = $state(0);
	let listReading = $state(false);

	async function fetchLoadbalancers(opts?: { refresh?: boolean }) {
		const owner = listOwner;
		const version = ++listVersion;
		const current = () => api.isCurrent() && version === listVersion && owner === listOwner;
		listReading = true;
		try {
			const rows = await api.get<LoadBalancer[]>('/api/v1/admin/all-loadbalancers', token, projectId, opts);
			if (!current()) return;
			loadbalancers = rows;
			loadedOwner = owner;
			if (selection.count > 0) {
				selection.retain(loadbalancers.filter((lb) => !isDroverLoadBalancer(lb) && !!lb.project_id && lb.project_id === $auth.projectId).map((lb) => lb.id));
			}
			error = '';
		} catch (e) {
			if (!current()) return;
			error = e instanceof ApiError ? e.message : t('loadbalancersPage.error.server');
		} finally {
			if (current()) { loading = false; listReading = false; }
		}
	}

	async function bulkDelete() {
		const ids = [...selection.ids].filter((id) => selectableIds.has(id));
		if (ids.length === 0) return;
		if (!await confirmDialog(t('loadbalancersPage.deleteDialog.body', { count: ids.length }))) return;
		const tokenSnapshot = token;
		const projectSnapshot = projectId;
		busy = true;
		try {
			const results = await executeBulkMutations(ids, (id) => api.delete(`/api/v1/loadbalancers/${id}`, tokenSnapshot, projectSnapshot));
			if (!api.isCurrent()) return;
			const succeeded = results.filter((result) => result.ok).map((result) => result.id);
			if (projectSnapshot === ($auth.projectId ?? undefined)) selection.remove(succeeded);
			if (succeeded.length > 0) toast.success(t('loadbalancersPage.toast.deleteRequested', { count: succeeded.length }));
			const failedCount = results.length - succeeded.length;
			if (failedCount > 0) toast.error(t('loadbalancersPage.toast.deleteFailed', { count: failedCount }));
			if (projectSnapshot === ($auth.projectId ?? undefined)) await fetchLoadbalancers({ refresh: true });
		} finally {
			busy = false;
		}
	}
	const ar = createAutoRefresh(() => fetchLoadbalancers(), {
		storageKey: 'admin-loadbalancers',
		invokeOnMount: false,
		defaultInterval: 30,
		intervalOptions: [15, 30, 60]
	});
	createTargetedRefresh<LoadBalancer>({
		enabled: () => ar.active && !!token && !listReading && loadedOwner === listOwner && api.isCurrent(),
		scope: () => `${listOwner}:${listVersion}`,
		targets: () => loadbalancers.filter((lb) => isPendingLoadBalancer(lb.status)).map((lb) => lb.id),
		read: (id, signal) => api.get(`/api/v1/admin/loadbalancers/${encodeURIComponent(id)}`, token, projectId, { cache: 'no-store', signal }),
		apply: (id, observed) => {
			const index = loadbalancers.findIndex((lb) => lb.id === id);
			if (index !== -1) loadbalancers[index] = mergeLoadBalancerStatus(loadbalancers[index], observed);
		},
	});

	function openLbPanel(id: string) {
		selectedLbId = id;
	}

	function closeLbPanel() {
		selectedLbId = null;
	}

	onMount(() => {
		fetchLoadbalancers();
	});
</script>

{#snippet inventoryState()}
	{#if error}
		<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm mb-4">{error}</div>
	{:else if loading && !loadbalancers.length}
		<LoadingState variant="surface" label={t('loadbalancersPage.loading')} />
	{:else if !loadbalancers.length}
		<div class="text-center py-20 text-ink-2 bg-surface-base/20 border border-line/50 rounded-lg">
			<div class="text-5xl mb-4">{t('loadbalancersPage.emptyIcon')}</div>
			<p class="text-lg">{t('loadbalancersPage.empty')}</p>
		</div>
	{:else}
		<p class="my-3 text-sm text-ink-2">{commonT('table.noMatches')}</p>
	{/if}
{/snippet}

<PageShell class="bulk-selection-page">
	<PageHeader breadcrumb={t('loadbalancersPage.breadcrumb')} title={t('loadbalancersPage.title')}>
		{#snippet actions()}
			<AutoRefreshControl
				bind:active={ar.active}
				bind:intervalSeconds={ar.intervalSeconds}
				intervalOptions={ar.intervalOptions}
				refreshing={loading}
				onManualRefresh={() => fetchLoadbalancers({ refresh: true })}
			/>
		{/snippet}
	</PageHeader>

	<RegexSearch id="loadbalancer-search" bind:value={search} />
	<TableViewControls {view} />
	{#if error && view.rows.length}{@render inventoryState()}{/if}
		<div class="flex justify-end mb-3">
			<SelectionToolbar
				label={t('loadbalancersPage.title')}
				ariaLabel={t('loadbalancersPage.selection.all')}
				checked={allSelected}
				indeterminate={indeterminate}
				selectedCount={selectedCount}
				disabled={busy || selectableIds.size === 0}
				onToggle={() => selection.toggleAll(selectableIds)}
			/>
		</div>
		<ResponsiveTable>
			{#snippet cards()}
				{#each view.rows as lb (lb.id)}
					{@const isProtected = isDroverLoadBalancer(lb)}
					<CompactResourceCard selected={selection.has(lb.id)}>
						<div class="flex items-start gap-2"><SelectionCheckbox checked={selection.has(lb.id)} disabled={busy || !selectableIds.has(lb.id)} unavailable={!selectableIds.has(lb.id)} title={isProtected ? t('loadbalancersPage.selection.protected') : undefined} ariaLabel={t('loadbalancersPage.selection.item', { name: lb.name || lb.id.slice(0, 12) })} onclick={() => selection.toggle(lb.id)} /><button type="button" class="min-h-11 min-w-0 flex-1 break-all text-left font-medium text-ink-0" onclick={() => openLbPanel(lb.id)}>{lb.name || lb.id.slice(0, 12)}</button><StatusChip status={lb.status ?? '—'} /></div>
						<div class="space-y-1 break-all text-xs text-ink-2"><p>{t('loadbalancersPage.table.vipAddress')}: {lb.vip_address ?? '—'}</p><p>{t('loadbalancersPage.table.operatingStatus')}: {lb.operating_status ?? '—'}</p><p>{t('loadbalancersPage.table.projectId')}: {lb.project_id?.slice(0, 8) ?? '—'}</p></div>
						{#snippet actions()}<Button variant="secondary" size="sm" onclick={() => openLbPanel(lb.id)}>{t('loadbalancersPage.actions.details')}</Button>{/snippet}
						{#snippet details()}<div class="space-y-2 break-all font-mono text-xs text-ink-2"><p>{lb.id}</p><p>{lb.project_id ?? '—'}</p>{#if isProtected}<p>{t('loadbalancersPage.selection.protected')}</p>{/if}</div>{/snippet}
					</CompactResourceCard>
				{/each}
					{#if !view.rows.length}{@render inventoryState()}{/if}
				<p class="col-span-full text-xs text-ink-2">{t('loadbalancersPage.summary.total', { count: loadbalancers.length })}</p>
			{/snippet}
		<div class="overflow-x-auto bg-surface-base/20 border border-line/50 rounded-lg p-5">
			<table class="w-full text-sm">
				<thead>
					<tr class="border-b border-line text-ink-2 text-xs uppercase tracking-wide">
						<th class="py-2 pr-3 w-8 text-left" aria-label={t('loadbalancersPage.selection.label')}></th>
						{#each columns as column (column.key)}<TableColumnHeader {view} columnKey={column.key} />{/each}
						<th class="text-left py-2">{t('loadbalancersPage.table.actions')}</th>
					</tr>
				</thead>
				<tbody>
					{#if !view.rows.length}<TablePlaceholderRow colspan={columns.length + 2}>{@render inventoryState()}</TablePlaceholderRow>{/if}
					{#each view.rows as lb (lb.id)}
						{@const isProtected = isDroverLoadBalancer(lb)}
						<tr class="resource-selection-surface border-b border-line/30 text-xs transition-colors hover:bg-surface-sunken/10" data-selected={selection.has(lb.id)}>
							<td class="py-3 pr-3 text-left" onclick={(e) => e.stopPropagation()}>
								<SelectionCheckbox
									checked={selection.has(lb.id)}
									disabled={busy || !selectableIds.has(lb.id)}
									unavailable={!selectableIds.has(lb.id)}
									title={isProtected ? t('loadbalancersPage.selection.protected') : undefined}
									ariaLabel={t('loadbalancersPage.selection.item', { name: lb.name || lb.id.slice(0, 12) })}
									onclick={() => selection.toggle(lb.id)}
								/>
							</td>
							<td class="p-0">
								<button
									type="button"
									onclick={() => openLbPanel(lb.id)}
									class="block w-full py-3 pr-4 font-semibold text-ink-0 hover:text-warm-text-hover transition-colors text-left"
									title={lb.name || lb.id}
								>
									<span class="max-md:block max-md:max-w-[40vw] max-md:truncate">
										{lb.name || lb.id.slice(0, 12)}
									</span>
								</button>
							</td>
							<td class="py-3 pr-4 text-ink-2 font-mono text-xs select-all" title={lb.project_id}>
								{lb.project_id ? lb.project_id.slice(0, 8) + '...' : '—'}
							</td>
							<td class="py-3 pr-4 text-ink-2 font-mono">
								{lb.vip_address ?? '—'}
							</td>
							<td class="py-3 pr-4 font-medium">
								<span class={lb.status === 'ACTIVE' ? 'text-green-400' : 'text-orange-400'}>
									{lb.status ?? '—'}
								</span>
							</td>
							<td class="py-3 pr-4">
								<span class={lb.operating_status === 'ONLINE' ? 'text-green-400' : lb.operating_status === 'OFFLINE' ? 'text-red-400' : 'text-ink-2'}>
									{lb.operating_status ?? '—'}
								</span>
							</td>
							<td class="py-3" onclick={(e) => e.stopPropagation()}>
								<button
									onclick={() => openLbPanel(lb.id)}
									class="px-2.5 py-1 text-xs bg-surface-sunken hover:bg-surface-selected text-ink-2 border border-line-2 rounded transition-colors"
								>
									{t('loadbalancersPage.actions.details')}
								</button>
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
			<div class="mt-4 text-xs text-ink-2">{t('loadbalancersPage.summary.total', { count: loadbalancers.length })}</div>
		</div>
		</ResponsiveTable>
</PageShell>

<BulkSelectionOverlay
	count={selectedCount}
	ariaLabel={t('loadbalancersPage.selection.bulkActions')}
	actions={[{ key: 'delete', label: t('loadbalancersPage.actions.delete'), tone: 'danger', onAction: bulkDelete }]}
	{busy}
	onClear={() => selection.clear()}
/>

{#if selectedLbId}
	<SlidePanel onClose={closeLbPanel} ariaLabel={t('loadbalancersPage.detailPanel.title')}>
		<LoadBalancerDetailPanel
			lbId={selectedLbId}
			isAdmin
			onClose={closeLbPanel}
			onDeleted={() => { fetchLoadbalancers({ refresh: true }); closeLbPanel(); }}
		/>
	</SlidePanel>
{/if}
