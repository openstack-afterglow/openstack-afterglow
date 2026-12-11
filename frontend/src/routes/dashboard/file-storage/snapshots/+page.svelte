<script lang="ts">
 import { authDisplayContext } from '$lib/stores/authDisplayContext';
 import { intlLocale } from '$lib/i18n/runtime.svelte';
 import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
 import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
 import Alert from '$lib/components/ui/Alert.svelte';
 import RegexSearch from '$lib/components/ui/RegexSearch.svelte';

	import { t as tl } from '$lib/i18n/ns/common';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { t } from '$lib/i18n/ns/file-storage';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { untrack } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { api, ApiError } from '$lib/api/client';
	import type { FileStorage, ShareSnapshot } from '$lib/types/fileStorage';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import { createCoalescedRefresh } from '$lib/utils/coalescedRefresh';
	import SnapshotCreateModal from '$lib/components/file-storage/SnapshotCreateModal.svelte';
	import SnapshotListTable from '$lib/components/file-storage/SnapshotListTable.svelte';
	import SnapshotsEmptyState from '$lib/components/file-storage/SnapshotsEmptyState.svelte';
	import { toast } from '$lib/stores/toast';
	import { betaFeatures } from '$lib/stores/betaFeatures';
	import BetaFeatureGate from '$lib/components/ui/BetaFeatureGate.svelte';
	import { createResourceSelection } from '$lib/utils/resourceSelection.svelte';
	import { executeBulkMutations } from '$lib/utils/bulkActions';
	import BulkSelectionOverlay, { type BulkSelectionAction } from '$lib/components/ui/BulkSelectionOverlay.svelte';

	let snapshots = $state<ShareSnapshot[]>([]);
	let fileStorages = $state<FileStorage[]>([]);
	let loading = $state(true);
	let refreshing = $state(false);
	let deleting = $state<string | null>(null);
	let error = $state('');
	let showModal = $state(false);
	let bulkBusy = $state(false);

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);
	const enabled = $derived($betaFeatures.fileStorageSnapshots);
	const selection = createResourceSelection();
	let search = $state('');
 const columns = $derived<TableColumn<ShareSnapshot>[]>([
  { key: 'name', label: t('snapshotTable.name'), value: row => row.name },
  { key: 'status', label: t('snapshotTable.status'), value: row => row.status },
  { key: 'size', label: t('snapshotTable.size'), value: row => row.size },
  { key: 'storage', label: t('snapshotTable.storageId'), value: row => row.share_id },
  { key: 'description', label: t('snapshotTable.description'), value: row => row.description },
  { key: 'created', label: t('snapshotTable.createdAt'), value: row => row.created_at },
 ]);
 const view = createTableView({ locale: intlLocale, rows: () => snapshots, columns: () => columns, search: () => search, searchable: row => [row.id, ...columns.map(column => column.value(row))].map(value => String(value ?? '')) });
 const selectableIds = $derived(new Set(view.rows.map((snapshot) => snapshot.id)));
	const fileStorageSnapshotsEnabled = $derived($betaFeatures.fileStorageSnapshots);

	function clearState() {
		snapshots = [];
		fileStorages = [];
		error = '';
	}

	async function fetchSnapshots(opts?: { refresh?: boolean }) {
		if (!enabled) {
			clearState();
			loading = false;
			return;
		}
		try {
			snapshots = await api.get<ShareSnapshot[]>('/api/v1/share-snapshots', token, projectId, opts);
			error = '';
		} catch (e) {
			error = e instanceof ApiError ? t('errors.loadWithStatus', { status: e.status }) : t('errors.server');
		} finally {
			loading = false;
		}
	}

	function prefetchFileStorages() {
		void api.prefetch('/api/v1/file-storage', token, projectId);
	}

	async function openCreateModal() {
		if (!enabled) return;
		try {
			fileStorages = await api.get<FileStorage[]>('/api/v1/file-storage', token, projectId);
		} catch {
			fileStorages = [];
		}
		showModal = true;
	}

	async function createSnapshot(form: { share_id: string; name: string; description: string }): Promise<string | true> {
		if (!enabled) return t('snapshots.betaDisabled');
		try {
			await api.post('/api/v1/share-snapshots', { share_id: form.share_id, name: form.name, description: form.description || undefined }, token, projectId);
			await refresh.invalidate();
			return true;
		} catch (e) {
			return e instanceof ApiError ? e.message : t('errors.create');
		}
	}

	async function deleteSnapshot(id: string, name: string) {
		if (!enabled || !await confirmDialog(t('snapshots.deleteConfirm', { name: name || id.slice(0, 8) }))) return;
		deleting = id;
		try {
			await api.delete(`/api/v1/share-snapshots/${id}`, token, projectId);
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
		if (!ids.length || !await confirmDialog(t('snapshots.bulkDeleteConfirm', { count: ids.length }))) return;
		const tokenSnapshot = token;
		const projectSnapshot = projectId;
		bulkBusy = true;
		try {
			const results = await executeBulkMutations(ids, (id) => api.delete(`/api/v1/share-snapshots/${id}`, tokenSnapshot, projectSnapshot));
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
	const refresh = createCoalescedRefresh((force) => fetchSnapshots(force ? { refresh: true } : undefined));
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
		storageKey: 'dashboard-file-storage-snapshots',
		defaultActive: true,
		defaultInterval: 15,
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
				<LoadingState variant="surface" label={tl('state.loadingNamed', { name: t('snapshots.title') })} />
	{:else if error}
	<Alert tone="danger" class="mb-4">{error}</Alert>
	{:else if snapshots.length === 0}
				<SnapshotsEmptyState onCreate={openCreateModal} />
	{/if}
{/snippet}

{#if !enabled}
	<PageShell><BetaFeatureGate title={t('snapshots.beta')} /></PageShell>
{:else}
	<SnapshotCreateModal bind:open={showModal} {fileStorages} onCreate={createSnapshot} />
	<PageShell class="bulk-selection-page">
		<PageHeader breadcrumb={t('snapshots.breadcrumb')} title={t('snapshots.title')}>
			{#snippet actions()}
				<AutoRefreshControl bind:active={ar.active} bind:intervalSeconds={ar.intervalSeconds} intervalOptions={ar.intervalOptions} refreshing={refreshing || loading} onManualRefresh={forceRefresh} />
				<button onclick={openCreateModal} onpointerenter={prefetchFileStorages} onfocus={prefetchFileStorages} class="bg-surface-selected hover:bg-surface-selected text-ink-0 text-sm font-medium px-4 py-2 rounded-lg transition-colors">{t('snapshots.create')}</button>
			{/snippet}
		</PageHeader>
 <RegexSearch id="SnapshotListTable-search" bind:value={search} />
 <TableViewControls {view} class={snapshots.length === 0 ? '' : 'lg:hidden'} />
 
		{#if error && view.rows.length > 0}<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm mb-4">{error}</div>{/if}
			<SnapshotListTable placeholder={loading || error || snapshots.length === 0 ? listPlaceholder : undefined} snapshots={view.rows} {view} {deleting} selectedIds={selection.ids} selectableIds={selectableIds} selectionDisabled={bulkBusy} onToggleSelect={(id) => selection.toggle(id)} onToggleAll={() => selection.toggleAll(selectableIds)} onDelete={deleteSnapshot} />
			<BulkSelectionOverlay count={selection.count} ariaLabel={t('snapshots.bulkActions')} actions={bulkActions} busy={bulkBusy} onClear={() => selection.clear()} />
	</PageShell>
{/if}
