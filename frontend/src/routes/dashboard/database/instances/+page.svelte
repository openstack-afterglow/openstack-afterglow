<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import { t as tr } from '$lib/i18n/ns/database';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { untrack } from 'svelte';
	import { detailTabUrl, type DbDetailTab } from '$lib/components/database/detailTabs';
	import { page } from '$app/state';
	import { readPersistedTour } from '$lib/tutorial/engine';
	import { pushState } from '$app/navigation';
	import { auth } from '$lib/stores/auth';
	import { api, ApiError } from '$lib/api/client';
	import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import BulkSelectionOverlay, { type BulkSelectionAction } from '$lib/components/ui/BulkSelectionOverlay.svelte';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import { createTargetedRefresh } from '$lib/utils/targetedRefresh.svelte';
	import { isDatabaseInstanceTransition, readDatabaseInstanceStatus } from '$lib/api/databaseInstanceStatus';
	import { createResourceSelection } from '$lib/utils/resourceSelection.svelte';
	import { executeBulkMutations } from '$lib/utils/bulkActions';
	import DbCreatePanel from '$lib/components/database/DbCreatePanel.svelte';
	import SlidePanel from '$lib/components/SlidePanel.svelte';
	import DbInstanceDetailPanel from '$lib/components/database/DbInstanceDetailPanel.svelte';
	import DbInstancesTable from '$lib/components/database/DbInstancesTable.svelte';
	import type { DbInstance } from '$lib/types/database';
	import { toast } from '$lib/stores/toast';
	import { Button, PageHeader, PageShell, ResourceToolbar } from '$lib/components/ui';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { createTableView } from '$lib/utils/tableView.svelte';
	import { dbInstanceColumns } from '$lib/utils/databaseTableColumns';
	import { authDisplayContext } from '$lib/stores/authDisplayContext';

	let instances = $state<DbInstance[]>([]);
	let loading = $state(true);
	let refreshing = $state(false);
	let deleting = $state<string | null>(null);
	let restarting = $state<string | null>(null);
	let showCreatePanel = $state(false);
	// The instance this page just created; only its row carries the tutorial delete anchor.
	let lastCreatedId = $state<string | null>(null);
	const selectedInstanceId = $derived(page.state.dbDetail?.id);
	const selection = createResourceSelection();
	let bulkBusy = $state(false);
	let search = $state('');
	const view = createTableView({
		rows: () => instances,
		columns: dbInstanceColumns,
		search: () => search,
		searchable: (row) => [row.name, row.id, row.status, row.datastore?.type ?? '', row.datastore?.version ?? '', String(row.size ?? ''), row.created_at],
		locale: intlLocale,
	});
	const selectableIds = $derived(new Set(view.rows.map((instance) => instance.id)));
	$effect(() => {
		const visibleIds = view.rows.map((instance) => instance.id);
		untrack(() => selection.retain(visibleIds));
	});

	function prefetchCreateMetadata() {
		const token = $auth.token ?? undefined;
		const projectId = $auth.projectId ?? undefined;
		void api.prefetch('/api/v1/database-instances/flavors', token, projectId);
		void api.prefetch('/api/v1/database-instances/datastores', token, projectId);
	}

	function openPanel(id: string) {
		const tab = readPersistedTour()?.tourId === 'database-backups' ? 'backups' : 'overview';
		const url = new URL(page.url);
		url.pathname = `/dashboard/database/instances/${id}`;
		if (tab === 'backups') url.searchParams.set('tab', tab);
		else url.searchParams.delete('tab');
		pushState(url, { dbDetail: { id, tab } });
	}

	function selectPanelTab(tab: DbDetailTab) {
		if (!selectedInstanceId) return;
		// Shallow routing retains the list's page.url, not the visible detail URL.
		pushState(detailTabUrl(new URL(window.location.href), tab), { dbDetail: { id: selectedInstanceId, tab } });
	}

	function closePanel() {
		pushState('/dashboard/database/instances', {});
	}

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);

	let inventoryLoaded = $state(false);
	let loadGeneration = $state(0);
	let reconcileStatus = false;
	async function load(force = false) {
		const generation = ++loadGeneration;
		if (!inventoryLoaded) loading = true;
		else refreshing = true;
		const tokenSnapshot = $auth.token ?? undefined;
		const projectSnapshot = $auth.projectId ?? undefined;
		const ownerSnapshot = $authDisplayContext.key;
		const current = () => displayOwner === ownerSnapshot && generation === loadGeneration;
		try {
			const nextInstances = await api.get<DbInstance[]>('/api/v1/database-instances', tokenSnapshot, projectSnapshot,
				force || reconcileStatus ? { refresh: true } : undefined);
			if (!current()) return;
			reconcileStatus = false;
			instances = nextInstances;
			inventoryLoaded = true;
			selection.retain(nextInstances.map((instance) => instance.id));
		} catch {
			if (current()) {
				instances = [];
				selection.clear();
			}
		} finally {
			if (current()) {
				loading = false;
				refreshing = false;
			}
		}
	}

	const forceRefresh = () => load(true);

	async function deleteInstance(id: string, name: string) {
		if (!await confirmDialog(tr('instances.deleteConfirm', { name: name || id.slice(0, 8) }))) return;
		deleting = id;
		try {
			await api.delete(`/api/v1/database-instances/${id}`, token, projectId);
			await load();
		} catch (e) {
			toast.error(tr('errors.delete', { error: e instanceof ApiError ? e.message : String(e) }));
		} finally {
			deleting = null;
		}
	}

	async function restartInstance(id: string, name: string) {
		if (!await confirmDialog(tr('instances.restartConfirm', { name: name || id.slice(0, 8) }), { confirmLabel: tr('actions.restart'), confirmVariant: 'accent' })) return;
		restarting = id;
		try {
			await api.post(`/api/v1/database-instances/${id}/restart`, {}, token, projectId);
			await load();
		} catch (e) {
			toast.error(tr('errors.restart', { error: e instanceof ApiError ? e.message : String(e) }));
		} finally {
			restarting = null;
		}
	}
	async function runBulk(action: 'restart' | 'delete') {
		const snapshot = [...selection.ids];
		if (snapshot.length === 0) return;
		if (!await confirmDialog(action === 'restart' ? tr('bulk.restartConfirm', { count: snapshot.length }) : tr('bulk.deleteConfirm', { count: snapshot.length }))) return;
		const tokenSnapshot = $auth.token ?? undefined;
		const projectSnapshot = $auth.projectId ?? undefined;
		bulkBusy = true;
		try {
			const results = await executeBulkMutations(snapshot, (id) => action === 'restart'
				? api.post(`/api/v1/database-instances/${id}/restart`, {}, tokenSnapshot, projectSnapshot)
				: api.delete(`/api/v1/database-instances/${id}`, tokenSnapshot, projectSnapshot));
			const successful = results.filter((result) => result.ok).map((result) => result.id);
			const failed = results.length - successful.length;
			if (successful.length > 0) toast.success(action === 'restart' ? tr('bulk.restartSuccess', { count: successful.length }) : tr('bulk.deleteSuccess', { count: successful.length }));
			if (failed > 0) toast.error(action === 'restart' ? tr('bulk.restartFailed', { count: failed }) : tr('bulk.deleteFailed', { count: failed }));
			if ($auth.projectId === projectSnapshot) {
				selection.remove(successful);
				await load();
			}
		} finally {
			bulkBusy = false;
		}
	}

	const bulkActions: BulkSelectionAction[] = [
		{ key: 'restart', label: tr('actions.restart'), tone: 'warning', onAction: () => runBulk('restart') },
		{ key: 'delete', label: tr('actions.delete'), tone: 'danger', onAction: () => runBulk('delete') },
	];

	const ar = createAutoRefresh(() => load(), {
		storageKey: 'dashboard-database-instances',
		invokeOnMount: false,
		defaultActive: true,
		defaultInterval: 15,
		intervalOptions: [10, 15, 30, 60],
	});
	const displayOwner = $derived($authDisplayContext.key);

	const statusTargets = $derived(instances.filter((row) => isDatabaseInstanceTransition(row.status)).map((row) => row.id));
	createTargetedRefresh({
		enabled: () => ar.active && $authDisplayContext.ready && !loading && !refreshing,
		scope: () => JSON.stringify([displayOwner, loadGeneration, selectedInstanceId]),
		targets: () => statusTargets,
		read: (id, signal) => readDatabaseInstanceStatus(api, '/api/v1/database-instances', id, token, projectId, signal),
		apply(id, detail) {
			const index = instances.findIndex((row) => row.id === id);
			if (index === -1) return;
			if (detail) {
				if (instances[index].status !== detail.status) reconcileStatus = true;
				instances[index].status = detail.status;
			} else {
				reconcileStatus = true;
				instances.splice(index, 1);
				selection.remove([id]);
			}
		},
	});

	$effect(() => {
		void displayOwner;
		untrack(() => {
			instances = [];
			reconcileStatus = false;
			inventoryLoaded = false;
			loadGeneration += 1;
			refreshing = false;
			loading = $authDisplayContext.ready;
			search = '';
			view.reset();
			selection.clear();
			if ($authDisplayContext.ready) void load();
		});
	});
</script>

<DbCreatePanel bind:open={showCreatePanel} onCreatedId={(id) => (lastCreatedId = id)} onCreated={load} />

{#if selectedInstanceId}
	<SlidePanel onClose={closePanel} ariaLabel={tr('instances.detail')} width="w-full md:w-[70vw] max-w-4xl">
		<DbInstanceDetailPanel
			instanceId={selectedInstanceId}
			active={page.state.dbDetail?.tab}
			onselect={selectPanelTab}
			token={$auth.token ?? undefined}
			projectId={$auth.projectId ?? undefined}
			onClose={closePanel}
			onDeleted={() => { closePanel(); load(); }}
		/>
	</SlidePanel>
{/if}

<PageShell class="bulk-selection-page space-y-4">
	<PageHeader breadcrumb={tr('breadcrumbs.instances')} title={tr('instances.title')}>
		{#snippet actions()}
			<TutorialStartButton tour="database-instances" compactOnMobile />
			<Button onclick={() => (showCreatePanel = true)} onintent={prefetchCreateMetadata} variant="primary" dataTour="database-instances-create-open">{tr('actions.createInstance')}</Button>
		{/snippet}
	</PageHeader>
	<ResourceToolbar label={tr('instances.toolbar')}>
		<TableControls {view} id="database-instances-search" bind:search class="lg:hidden" />
		{#snippet actions()}
			<AutoRefreshControl
				bind:active={ar.active}
				bind:intervalSeconds={ar.intervalSeconds}
				intervalOptions={ar.intervalOptions}
				refreshing={refreshing || loading}
				onManualRefresh={forceRefresh}
			/>
		{/snippet}
	</ResourceToolbar>

	<div data-tour="database-instances-list">
		<DbInstancesTable
			{instances}
			{view}
			{loading}
			{refreshing}
			{restarting}
			{deleting}
			highlightId={lastCreatedId}
			selectedIds={selection.ids}
			selectableIds={selectableIds}
			selectionDisabled={bulkBusy}
			onToggleSelect={(id) => selection.toggle(id)}
			onToggleAll={() => selection.toggleAll(selectableIds)}
			onOpen={openPanel}
			onRestart={restartInstance}
			onDelete={deleteInstance}
		/>
	</div>
	{#if !loading}
		<BulkSelectionOverlay count={selection.count} ariaLabel={tr('instances.bulkLabel')} actions={bulkActions} busy={bulkBusy} onClear={() => selection.clear()} />
	{/if}
</PageShell>
