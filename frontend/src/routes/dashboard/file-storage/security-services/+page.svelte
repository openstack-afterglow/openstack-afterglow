<script lang="ts">
 import { authDisplayContext } from '$lib/stores/authDisplayContext';
 import { intlLocale } from '$lib/i18n/runtime.svelte';
 import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
 import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
 import RegexSearch from '$lib/components/ui/RegexSearch.svelte';

	import { t as tl } from '$lib/i18n/ns/common';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { t } from '$lib/i18n/ns/file-storage';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { untrack } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { api, ApiError } from '$lib/api/client';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import { createCoalescedRefresh } from '$lib/utils/coalescedRefresh';
	import type { SecurityService, ShareNetwork } from '$lib/types/securityService';
	import SecurityServiceCreateModal from '$lib/components/dashboard/file-storage/security-services/SecurityServiceCreateModal.svelte';
	import SecurityServiceAttachModal from '$lib/components/dashboard/file-storage/security-services/SecurityServiceAttachModal.svelte';
	import SecurityServiceTable from '$lib/components/dashboard/file-storage/security-services/SecurityServiceTable.svelte';
	import { toast } from '$lib/stores/toast';
	import { betaFeatures } from '$lib/stores/betaFeatures';
	import BetaFeatureGate from '$lib/components/ui/BetaFeatureGate.svelte';
	import { createResourceSelection } from '$lib/utils/resourceSelection.svelte';
	import { executeBulkMutations } from '$lib/utils/bulkActions';
	import BulkSelectionOverlay, { type BulkSelectionAction } from '$lib/components/ui/BulkSelectionOverlay.svelte';

	let services = $state<SecurityService[]>([]);
	let shareNetworks = $state<ShareNetwork[]>([]);
	let loading = $state(true);
	let refreshing = $state(false);
	let deleting = $state<string | null>(null);
	let error = $state('');
	let showModal = $state(false);
	let showAttachModal = $state(false);
	let creating = $state(false);
	let attaching = $state(false);
	let createError = $state('');
	let attachError = $state('');
	let selectedServiceId = $state('');
	let selectedNetworkId = $state('');
	let bulkBusy = $state(false);

	const token = $derived($auth.token ?? undefined);
	const securityServicesEnabled = $derived($betaFeatures.fileStorageSecurityServices);
	const projectId = $derived($auth.projectId ?? undefined);
	const enabled = $derived($betaFeatures.fileStorageSecurityServices);
	const selection = createResourceSelection();
	let search = $state('');
 const columns = $derived<TableColumn<SecurityService>[]>([
  { key: 'name', label: t('securityTable.name'), value: row => row.name },
  { key: 'type', label: t('securityTable.type'), value: row => row.type },
  { key: 'status', label: t('securityTable.status'), value: row => row.status },
  { key: 'dns', label: t('securityTable.dnsIp'), value: row => row.dns_ip },
  { key: 'server', label: t('securityTable.server'), value: row => row.server },
  { key: 'domain', label: t('securityTable.domain'), value: row => row.domain },
 ]);
 const view = createTableView({ locale: intlLocale, rows: () => services, columns: () => columns, search: () => search, searchable: row => [row.id, ...columns.map(column => column.value(row))].map(value => String(value ?? '')) });
 const selectableIds = $derived(new Set(view.rows.map((service) => service.id)));

	function clearState() {
		services = [];
		shareNetworks = [];
		error = '';
		createError = '';
		attachError = '';
	}

	async function fetchServices(opts?: { refresh?: boolean }) {
		if (!enabled) {
			clearState();
			loading = false;
			return;
		}
		try {
			services = await api.get<SecurityService[]>('/api/v1/security-services', token, projectId, opts);
			error = '';
		} catch (e) {
			error = e instanceof ApiError ? t('errors.loadWithStatus', { status: e.status }) : t('errors.server');
		} finally {
			loading = false;
		}
	}

	type CreateForm = { type: string; name: string; description: string; dns_ip: string; server: string; domain: string; user: string; password: string };
	async function createService(form: CreateForm): Promise<boolean> {
		if (!enabled || !form.name.trim()) return false;
		creating = true;
		createError = '';
		try {
			await api.post('/api/v1/security-services', form, token, projectId);
			await refresh.invalidate();
			return true;
		} catch (e) {
			createError = e instanceof ApiError ? e.message : t('errors.create');
			return false;
		} finally {
			creating = false;
		}
	}

	async function openAttachModal(id: string) {
		if (!enabled) return;
		selectedServiceId = id;
		selectedNetworkId = '';
		attachError = '';
		showAttachModal = true;
		try {
			shareNetworks = await api.get<ShareNetwork[]>('/api/v1/share-networks', token, projectId);
		} catch {
			shareNetworks = [];
		}
	}

	async function attachToNetwork(): Promise<boolean> {
		if (!enabled || !selectedNetworkId) return false;
		attaching = true;
		try {
			await api.post(`/api/v1/security-services/${selectedServiceId}/attach?share_network_id=${selectedNetworkId}`, {}, token, projectId);
			await refresh.invalidate();
			toast.success(t('security.attachSuccess'));
			return true;
		} catch (e) {
			attachError = e instanceof ApiError ? e.message : t('security.attachFailed');
			return false;
		} finally {
			attaching = false;
		}
	}

	async function deleteService(id: string, name: string) {
		if (!enabled || !await confirmDialog(t('security.deleteConfirm', { name }))) return;
		deleting = id;
		try {
			await api.delete(`/api/v1/security-services/${id}`, token, projectId);
			selection.remove([id]);
			await refresh.invalidate();
		} catch (e) {
			toast.error(t('errors.deleteWithMessage', { message: e instanceof ApiError ? e.message : String(e) }));
		} finally {
			deleting = null;
		}
	}

	async function runBulkDelete() {
		const ids = [...selection.ids];
		if (!ids.length || !await confirmDialog(t('security.bulkDeleteConfirm', { count: ids.length }))) return;
		const tokenSnapshot = token;
		const projectSnapshot = projectId;
		bulkBusy = true;
		try {
			const results = await executeBulkMutations(ids, (id) => api.delete(`/api/v1/security-services/${id}`, tokenSnapshot, projectSnapshot));
			const successful = results.filter((result) => result.ok).map((result) => result.id);
			const failed = results.length - successful.length;
			if (successful.length) toast.success(t('bulk.deleteSuccess', { count: successful.length }));
			if (failed) toast.error(t('bulk.deleteFailed', { count: failed }));
			if ($auth.projectId === projectSnapshot) {
				selection.remove(successful);
				await refresh.invalidate();
			}
		} finally {
			bulkBusy = false;
		}
	}

	const bulkActions = $derived<BulkSelectionAction[]>([{ key: 'delete', label: t('actions.delete'), tone: 'danger', onAction: runBulkDelete }]);
	const refresh = createCoalescedRefresh((force) => fetchServices(force ? { refresh: true } : undefined));
	$effect(() => () => refresh.dispose());

	async function forceRefresh() {
		refreshing = true;
		try {
			await refresh.run(true);
		} finally {
			refreshing = false;
		}
	}

	const ar = createAutoRefresh(() => refresh.run(false), {
		storageKey: 'dashboard-file-storage-sec',
		defaultActive: true,
		defaultInterval: 60,
		intervalOptions: [10, 15, 30, 60],
		invokeOnMount: false,
	});
	$effect(() => {
		if (!enabled) {
			clearState();
			selection.clear();
			loading = false;
			return;
		}
		if (!$auth.projectId) return;
		untrack(() => {
			selection.clear();
			void refresh.run(false);
		});
	});
	$effect(() => {
		const ids = selectableIds;
		untrack(() => selection.retain(ids));
	});
 let viewOwner = '';
 $effect(() => authDisplayContext.subscribe(({ key }) => {
  if (viewOwner === key) return;
  viewOwner = key;
  untrack(() => { search = ''; view.reset(); });
 }));
</script>

{#snippet listPlaceholder()}
	{#if loading}
				<LoadingState variant="surface" label={tl('state.loadingNamed', { name: t('security.title') })} />
	{:else if error}
	<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm mb-4">{error}</div>
	{:else if services.length === 0}
	<p role="status" class="py-4 text-sm text-ink-2">{t('securityTable.empty')}</p>
	{:else}
	<p role="status" class="py-4 text-sm text-ink-2">{tl('table.noMatches')}</p>
	{/if}
{/snippet}

{#if !enabled}
	<PageShell><BetaFeatureGate title={t('security.beta')} /></PageShell>
{:else}
	<SecurityServiceCreateModal bind:open={showModal} {creating} error={createError} onSubmit={createService} />
	<SecurityServiceAttachModal bind:open={showAttachModal} {shareNetworks} {attaching} error={attachError} bind:selectedNetworkId onAttach={attachToNetwork} />
	<PageShell class="bulk-selection-page">
		<PageHeader breadcrumb={t('security.breadcrumb')} title={t('security.title')}>
			{#snippet actions()}
				<AutoRefreshControl bind:active={ar.active} bind:intervalSeconds={ar.intervalSeconds} intervalOptions={ar.intervalOptions} refreshing={refreshing || loading} onManualRefresh={forceRefresh} />
				<button onclick={() => showModal = true} class="bg-surface-selected hover:bg-surface-selected text-ink-0 text-sm font-medium px-4 py-2 rounded-lg transition-colors">{t('security.create')}</button>
			{/snippet}
		</PageHeader>
		<p class="text-sm text-ink-2 mb-6">{t('security.description')}</p>
 <RegexSearch id="SecurityServiceTable-search" bind:value={search} />
 <TableViewControls {view} class={loading ? '' : 'lg:hidden'} />
 
		{#if error && view.rows.length > 0}<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm mb-4">{error}</div>{/if}
			<SecurityServiceTable placeholder={listPlaceholder} services={view.rows} {view} {deleting} selectedIds={selection.ids} selectableIds={selectableIds} selectionDisabled={bulkBusy} onToggleSelect={(id) => selection.toggle(id)} onToggleAll={() => selection.toggleAll(selectableIds)} onAttachClick={openAttachModal} onDelete={deleteService} />
			<BulkSelectionOverlay count={selection.count} ariaLabel={t('security.bulkActions')} actions={bulkActions} busy={bulkBusy} onClear={() => selection.clear()} />
	</PageShell>
{/if}
