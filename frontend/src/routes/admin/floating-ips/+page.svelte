<script lang="ts">
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
	import { t as commonT } from '$lib/i18n/ns/common';
	import { t as tNetwork } from '$lib/i18n/ns/network-pages';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import { t as scopeT } from '$lib/i18n/ns/domain-admin';
	let inventoryError = $state('');
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { onDestroy, onMount } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { api as baseApi, ApiError } from '$lib/api/client';
	import { createAdminInventoryApi } from '$lib/api/adminInventoryScope';
	const api = createAdminInventoryApi(baseApi);
	onDestroy(api.dispose);
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import type { FloatingIpInfo, NetworkInfo } from '$lib/types/networks';
	import Modal from '$lib/components/ui/Modal.svelte';
	import { t } from '$lib/i18n/ns/admin-network';
	import RichText from '$lib/i18n/RichText.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
	import RegexSearch from '$lib/components/ui/RegexSearch.svelte';
	import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
	let search = $state('');
	const columns: TableColumn<FloatingIpInfo>[] = $derived([
		{ key: 'floating', label: t('floatingIpsPage.table.floatingIp'), value: (row) => row.floating_ip_address },
		{ key: 'fixed', label: t('floatingIpsPage.table.fixedIp'), value: (row) => row.fixed_ip_address },
		{ key: 'status', label: t('floatingIpsPage.table.status'), value: (row) => row.port_id ? t('floatingIpsPage.status.assigned') : t('floatingIpsPage.status.unassigned') },
		{ key: 'project', label: t('floatingIpsPage.table.project'), value: (row) => row.project_id },
	]);
	const view = createTableView({ locale: intlLocale, rows: () => fips, columns: () => columns, search: () => search,
		searchable: (row) => [row.id, row.floating_ip_address, row.fixed_ip_address, row.project_id, row.port_id, row.port_id ? t('floatingIpsPage.status.assigned') : t('floatingIpsPage.status.unassigned')].filter((value) => value != null).map(String) });
	let viewOwner = '';
	$effect(() => {
		const owner = JSON.stringify([$auth.userId, $auth.projectId, Boolean($auth.token)]);
		if (owner !== viewOwner) { viewOwner = owner; search = ''; view.reset(); }
	});

	let fips = $state<FloatingIpInfo[]>([]);
	let loading = $state(true);
	let inventoryLoaded = false;

	// 생성 모달
	let showCreate = $state(false);
	let creating = $state(false);
	let createError = $state('');
	let externalNets = $state<NetworkInfo[]>([]);
	let selectedNetId = $state('');

	// 삭제 확인
	let deleteFip = $state<FloatingIpInfo | null>(null);
	let deleting = $state(false);
	let deleteError = $state('');
	// Only the floating IP this page just created carries the tutorial delete anchor.
	let createdFipId = $state<string | null>(null);

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);

	async function load(force = false) {
		// Only the first read blocks the list; later refreshes patch the rows that are already shown.
		if (!inventoryLoaded) loading = true;
		inventoryError = '';
		try {
			fips = await api.get<FloatingIpInfo[]>('/api/v1/admin/all-floating-ips', token, projectId, { refresh: force });
		} catch (reason) {
			fips = []; inventoryError = reason instanceof Error ? reason.message : scopeT('state.unavailable');
		} finally {
			loading = false;
			inventoryLoaded = true;
		}
	}

	function prefetchExternalNetworks() {
		if (api.isCurrent()) void baseApi.prefetch('/api/v1/admin/all-networks', token, projectId);
	}

	async function openCreate() {
		showCreate = true; createError = '';
		try {
			const nets = await baseApi.get<NetworkInfo[]>('/api/v1/admin/all-networks', token, projectId);
			if (!api.isCurrent()) return;
			externalNets = nets.filter(n => n.is_external);
			selectedNetId = externalNets.length > 0 ? externalNets[0].id : '';
		} catch {
			if (api.isCurrent()) externalNets = [];
		}
	}

	async function createFip() {
		if (!selectedNetId) return;
		creating = true; createError = '';
		try {
			const created = await api.post<{ id: string }>('/api/v1/admin/floating-ips', { floating_network_id: selectedNetId }, token, projectId);
			createdFipId = created.id;
			showCreate = false; await load();
		} catch (e) { createError = e instanceof ApiError ? e.message : t('floatingIpsPage.error.createFailed'); } finally { creating = false; }
	}

	async function confirmDelete() {
		if (!deleteFip) return;
		deleting = true; deleteError = '';
		try {
			await api.delete(`/api/v1/admin/floating-ips/${deleteFip.id}`, token, projectId);
			deleteFip = null; await load();
		} catch (e) { deleteError = e instanceof ApiError ? e.message : t('floatingIpsPage.error.deleteFailed'); } finally { deleting = false; }
	}

	const ar = createAutoRefresh(load, {
		storageKey: 'admin-floating-ips',
		invokeOnMount: false,
		defaultActive: true,
		defaultInterval: 30,
		intervalOptions: [15, 30, 60]
	});

	onMount(load);
</script>

{#snippet inventoryState()}
	{#if inventoryError}<Alert tone="danger">{inventoryError}</Alert>
	{:else if loading}<LoadingState variant="surface" label={t('floatingIpsPage.loading')} />
	{:else}<p class="my-3 text-sm text-ink-2">{fips.length ? commonT('table.noMatches') : tNetwork('floatingIpCard.empty')}</p>
	{/if}
{/snippet}

<PageShell>
	<PageHeader breadcrumb={t('floatingIpsPage.breadcrumb')} title={t('floatingIpsPage.title')}>
		{#snippet actions()}
			<TutorialStartButton tour="admin-floating-ips" compactOnMobile />
			<button data-tour="admin-floating-ips-create-open" onclick={openCreate} onpointerenter={prefetchExternalNetworks} onfocus={prefetchExternalNetworks} class="px-4 py-2 bg-action-warm hover:bg-action-warm-hover text-action-on-warm text-sm font-medium rounded-lg">{t('floatingIpsPage.actions.create')}</button>
			<AutoRefreshControl
				bind:active={ar.active}
				bind:intervalSeconds={ar.intervalSeconds}
				intervalOptions={ar.intervalOptions}
				refreshing={loading}
				onManualRefresh={ar.refresh}
			/>
		{/snippet}
	</PageHeader>

	<RegexSearch id="floating-ip-search" bind:value={search} />
	<TableViewControls {view} />
	{#if inventoryError && view.rows.length}<Alert tone="danger">{inventoryError}</Alert>{/if}
		<ResponsiveTable>
			{#snippet cards()}
				{#each view.rows as f (f.id)}
					<CompactResourceCard>
						<div class="flex flex-wrap items-start justify-between gap-2"><h2 class="break-all font-mono font-medium text-ink-0">{f.floating_ip_address}</h2><span class="text-xs text-ink-2">{f.port_id ? t('floatingIpsPage.status.assigned') : t('floatingIpsPage.status.unassigned')}</span></div>
						<div class="space-y-1 break-all text-xs text-ink-2"><p>{t('floatingIpsPage.table.fixedIp')}: {f.fixed_ip_address ?? '-'}</p><p>{t('floatingIpsPage.table.project')}: {f.project_id?.slice(0, 8) ?? '-'}</p></div>
						{#snippet actions()}{#if !f.port_id}<Button variant="danger" size="sm" onclick={() => { deleteFip = f; deleteError = ''; }} dataTour={f.id === createdFipId ? 'admin-floating-ips-delete' : undefined}>{t('floatingIpsPage.actions.delete')}</Button>{/if}{/snippet}
						{#snippet details()}<div class="space-y-2 break-all font-mono text-xs text-ink-2"><p>{f.id}</p><p>{f.project_id ?? '-'}</p></div>{/snippet}
					</CompactResourceCard>
				{/each}
				{#if !view.rows.length}{@render inventoryState()}{/if}
			{/snippet}
		<div class="overflow-x-auto">
			<table class="w-full text-sm">
				<thead>
					<tr class="border-b border-line text-ink-2 text-xs uppercase tracking-wide">
						{#each columns as column (column.key)}<TableColumnHeader {view} columnKey={column.key} />{/each}
						<th class="text-left py-2">{t('floatingIpsPage.table.actions')}</th>
					</tr>
				</thead>
				<tbody>
					{#if !view.rows.length}<TablePlaceholderRow colspan={columns.length + 1}>{@render inventoryState()}</TablePlaceholderRow>{/if}
					{#each view.rows as f (f.id)}
						<tr class="border-b border-line/50 text-xs hover:bg-surface-sunken/30 transition-colors" in:rowEnter out:rowExit use:rowChanged={f}>
							<td class="py-2 pr-4 font-mono text-green-400">{f.floating_ip_address}</td>
							<td class="py-2 pr-4 font-mono text-ink-2">{f.fixed_ip_address ?? '-'}</td>
							<td class="py-2 pr-4 {f.port_id ? 'text-green-400' : 'text-ink-2'}">
								{f.port_id ? t('floatingIpsPage.status.assigned') : t('floatingIpsPage.status.unassigned')}
							</td>
							<td class="py-2 pr-4 text-ink-2 font-mono">{f.project_id?.slice(0, 8) ?? '-'}</td>
							<td class="py-2">
								{#if !f.port_id}
									<button onclick={() => { deleteFip = f; deleteError = ''; }} data-tour={f.id === createdFipId ? 'admin-floating-ips-delete' : undefined}
										class="px-2 py-0.5 text-xs bg-red-900/30 hover:bg-red-900/50 text-red-400 rounded">{t('floatingIpsPage.actions.delete')}</button>
								{/if}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		</ResponsiveTable>
		<div class="mt-3 flex gap-4 text-xs text-ink-2" data-tour="admin-floating-ips-summary">
			<span>{t('floatingIpsPage.summary.total', { count: fips.length })}</span>
			<span class="text-green-400">{t('floatingIpsPage.summary.assigned', { count: fips.filter(f => f.port_id).length })}</span>
			<span>{t('floatingIpsPage.summary.unassigned', { count: fips.filter(f => !f.port_id).length })}</span>
		</div>
</PageShell>

<!-- 생성 모달 -->
<Modal bind:open={showCreate} ariaLabel={t('floatingIpsPage.createDialog.title')}>
	<div class="bg-surface-base border border-line-2 rounded-xl p-6 w-full max-w-md mx-4 shadow-[var(--shadow-restraint)]" data-tour="admin-floating-ips-create-form">
		<h2 class="text-lg font-semibold text-ink-0 mb-5">{t('floatingIpsPage.createDialog.title')}</h2>
		{#if createError}<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm mb-4">{createError}</div>{/if}
		<div>
			<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide" for="field-page-146">{t('floatingIpsPage.createDialog.externalNetwork')}</label>
			{#if externalNets.length === 0}
				<div class="text-xs text-red-400">{t('floatingIpsPage.createDialog.noExternalNetworks')}</div>
			{:else}
				<select id="field-page-146" bind:value={selectedNetId} class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus-visible:shadow-[var(--focus-ring)]">
					{#each externalNets as n}
						<option value={n.id}>{n.name || n.id.slice(0, 8)}</option>
					{/each}
				</select>
			{/if}
		</div>
		<div class="flex justify-end gap-3 mt-6">
			<button onclick={() => { showCreate = false; }} class="px-4 py-2 bg-surface-selected hover:bg-surface-selected text-ink-0 text-sm font-medium rounded-lg">{t('floatingIpsPage.actions.cancel')}</button>
			<button aria-busy={creating} onclick={createFip} disabled={creating || !selectedNetId} data-tour="admin-floating-ips-create-submit" class="px-4 py-2 bg-action-warm hover:bg-action-warm-hover text-action-on-warm text-sm font-medium rounded-lg disabled:opacity-30">{#if creating}<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" />{t('floatingIpsPage.actions.creating')}</span>{:else}{t('floatingIpsPage.createDialog.submit')}{/if}</button>
		</div>
	</div>
</Modal>

<!-- 삭제 확인 모달 -->
{#if deleteFip}
	<Modal open={true} onClose={() => { deleteFip = null; }} ariaLabel={t('floatingIpsPage.deleteDialog.title')}>
		<div class="bg-surface-base border border-line-2 rounded-xl p-6 w-full max-w-sm mx-4 shadow-[var(--shadow-restraint)]">
			<h2 class="text-lg font-semibold text-ink-0 mb-3">{t('floatingIpsPage.deleteDialog.title')}</h2>
			{#snippet addressSnippet(text: string)}<span class="text-ink-0 font-mono">{text}</span>{/snippet}
			<p class="text-sm text-ink-2 mb-4"><RichText segments={t.rich('floatingIpsPage.deleteDialog.body', { address: deleteFip.floating_ip_address })} tags={{ address: addressSnippet }} /></p>
			{#if deleteError}<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm mb-4">{deleteError}</div>{/if}
			<div class="flex justify-end gap-3">
				<button onclick={() => { deleteFip = null; }} class="px-4 py-2 bg-surface-selected hover:bg-surface-selected text-ink-0 text-sm font-medium rounded-lg">{t('floatingIpsPage.actions.cancel')}</button>
				<button aria-busy={deleting} onclick={confirmDelete} disabled={deleting} data-tour="admin-floating-ips-delete-confirm" class="px-4 py-2 bg-[var(--color-state-danger)]/10 hover:bg-[var(--color-state-danger)]/20 text-[var(--color-state-danger-text)] text-sm font-medium rounded-lg disabled:opacity-30">{#if deleting}<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" />{t('floatingIpsPage.actions.deleting')}</span>{:else}{t('floatingIpsPage.actions.delete')}{/if}</button>
			</div>
		</div>
	</Modal>
{/if}
