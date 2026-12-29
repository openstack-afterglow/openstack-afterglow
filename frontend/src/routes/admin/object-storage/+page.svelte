<script lang="ts">
	import Alert from '$lib/components/ui/Alert.svelte';
	import { t as scopeT } from '$lib/i18n/ns/domain-admin';
	let inventoryError = $state('');
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { t } from '$lib/i18n/ns/object-storage';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { onDestroy, untrack } from 'svelte';
	import { authDisplayContext } from '$lib/stores/authDisplayContext';
	import { createCoalescedRefresh, type CoalescedRefresh } from '$lib/utils/coalescedRefresh';
	import StatTile from '$lib/components/ui/StatTile.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { auth } from '$lib/stores/auth';
	import { api as baseApi, ApiError } from '$lib/api/client';
	import { createAdminInventoryApi } from '$lib/api/adminInventoryScope';
	import { adminInventoryScope } from '$lib/stores/adminInventoryScope';
	let api = createAdminInventoryApi(baseApi);

	import type { SwiftContainer } from '$lib/types/common';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { formatStorage } from '$lib/utils/format';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import BucketCreateModal from '$lib/components/object-storage/buckets/BucketCreateModal.svelte';
	import BucketTable from '$lib/components/object-storage/buckets/BucketTable.svelte';
	import QuarantineNotice from '$lib/components/object-storage/buckets/QuarantineNotice.svelte';
	import TrashNotice from '$lib/components/object-storage/buckets/TrashNotice.svelte';
	import { toast } from '$lib/stores/toast';
	import { createArrivals } from '$lib/components/object-storage/arrivals';
	import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';

	interface AccountMeta {
		container_count: number;
		object_count: number;
		bytes_used: number;
	}

	interface InventoryProject { project_id: string; project_name: string }
	interface UnavailableAccount extends InventoryProject { reason: 'denied' | 'failed' }
	interface AdminSwiftInventory { items: SwiftContainer[]; project_count: number; partial: boolean; unavailable_projects: UnavailableAccount[]; unprovisioned_projects: InventoryProject[] }
	let unavailableAccounts = $state<UnavailableAccount[]>([]);
	let unprovisionedAccounts = $state<InventoryProject[]>([]);
	let queriedProjects = $state(0);
	let partial = $state(false);

	let containers = $state<SwiftContainer[]>([]);
	let loading = $state(true);
	let inventoryLoaded = $state(false);
	let refreshing = $state(false);
	let deleting = $state<string | null>(null);
	let showModal = $state(false);
	const bucketArrivals = createArrivals();
	// Only the bucket this page just created carries the tutorial delete and result anchors.
	let createdBucketKey = $state<string | null>(null);
	const createdBucketDeleted = $derived(containers.some((c) => c.is_deleted && `${c.project_id ?? ''}/${c.name}` === createdBucketKey));

	const account = $derived<AccountMeta>({
		container_count: containers.length,
		object_count: containers.reduce((s, c) => s + (c.count || 0), 0),
		bytes_used: containers.reduce((s, c) => s + (c.bytes || 0), 0),
	});

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);

	const owner = $derived(JSON.stringify([$authDisplayContext.key, $adminInventoryScope.revision]));
	let lane: CoalescedRefresh | undefined;
	let controller = new AbortController();
	const owns = (requestOwner: string) => api.isCurrent() && requestOwner === owner;

	async function load(requestOwner: string, signal: AbortSignal, force: boolean) {
		if (!token || !owns(requestOwner)) return;
		if (!inventoryLoaded) loading = true;
		else refreshing = true;
		inventoryError = '';
		try {
			const result = await api.get<AdminSwiftInventory>(
				'/api/v1/admin/object-storage?include_quarantine=true&include_trash=true&include_deleted=true',
				token, projectId, { refresh: force, signal }
			);
			if (!owns(requestOwner)) return;
			containers = result.items;
			inventoryLoaded = true;
			unavailableAccounts = result.unavailable_projects;
			unprovisionedAccounts = result.unprovisioned_projects ?? [];
			queriedProjects = result.project_count;
			partial = result.partial;
		} catch (reason) {
			if (!owns(requestOwner)) return;
			inventoryError = reason instanceof Error ? reason.message : scopeT('state.unavailable');
		} finally {
			if (owns(requestOwner)) { loading = false; refreshing = false; }
		}
	}

	async function createContainer(name: string): Promise<string | true> {
		const requestOwner = owner;
		try {
			if (!projectId || !owns(requestOwner)) return t('buckets.adminPage.projectActionsOnly');
			await api.post('/api/v1/object-storage', { name }, token, projectId);
			if (!owns(requestOwner)) return true;
			createdBucketKey = `${projectId}/${name}`;
			await lane?.invalidate();
			return true;
		} catch (e) {
			return e instanceof ApiError ? e.message : t('buckets.adminPage.createFailed');
		}
	}

	function canDelete(container: SwiftContainer) {
		return !!projectId && container.project_id === projectId;
	}

	async function deleteContainer(container: SwiftContainer) {
		if (!canDelete(container)) return;
		const requestOwner = owner;
		const bucketProject = container.project_id;
		const name = container.name;
		if (!await confirmDialog(t('buckets.adminPage.deleteConfirm', { name }))) return;
		if (!canDelete(container) || !owns(requestOwner)) return;
		deleting = `${bucketProject}/${name}`;
		try {
			await api.delete(`/api/v1/object-storage/${encodeURIComponent(name)}`, token, bucketProject);
			if (owns(requestOwner)) await lane?.invalidate();
		} catch (e) {
			if (!owns(requestOwner)) return;
			toast.error(t('buckets.adminPage.deleteFailed', { error: e instanceof ApiError ? e.message : String(e) }));
		} finally {
			if (owns(requestOwner)) deleting = null;
		}
	}

	const ar = createAutoRefresh(force => lane?.run(force), {
		storageKey: 'admin-object-storage',
		invokeOnMount: false,
		defaultActive: true,
		defaultInterval: 30,
		intervalOptions: [15, 30, 60]
	});

	onDestroy(() => { api.dispose(); controller.abort(); lane?.dispose(); });
	$effect(() => {
		const requestOwner = owner;
		untrack(() => {
			api.dispose(); controller.abort(); lane?.dispose();
			api = createAdminInventoryApi(baseApi);
			controller = new AbortController();
			const signal = controller.signal;
			lane = createCoalescedRefresh(force => load(requestOwner, signal, force));
			containers = []; unavailableAccounts = []; unprovisionedAccounts = [];
			queriedProjects = 0; partial = false; inventoryLoaded = false;
			inventoryError = ''; loading = !!token; refreshing = false;
			showModal = false; createdBucketKey = null; deleting = null;
			void lane.run();
		});
	});
</script>

{#snippet listPlaceholder()}
	{#if inventoryError && !inventoryLoaded}<Alert tone="danger">{inventoryError}</Alert>
	{:else if loading}
		<LoadingState variant="section" />
	{:else if containers.length === 0}
		<div class="text-ink-2 text-sm">{partial ? t('buckets.adminPage.partialEmpty') : t('buckets.adminPage.empty')}</div>
	{/if}
{/snippet}

<BucketCreateModal bind:open={showModal} onCreate={createContainer} />

<PageShell>
	<PageHeader breadcrumb={t('buckets.adminPage.breadcrumb')} title={t('buckets.adminPage.title')}>
		{#snippet actions()}
			<TutorialStartButton tour="admin-object-storage" compactOnMobile />
			<button
				data-tour="admin-object-storage-create-open"
				onclick={() => { showModal = true; }}
				disabled={!projectId}
				class="text-xs text-action-on-warm bg-action-warm hover:bg-action-warm-hover transition-colors px-3 py-1.5 rounded border border-action-warm"
			>{t('buckets.adminPage.create')}</button>
			<AutoRefreshControl
				bind:active={ar.active}
				bind:intervalSeconds={ar.intervalSeconds}
				intervalOptions={ar.intervalOptions}
				refreshing={loading || refreshing}
				onManualRefresh={ar.refresh}
			/>
		{/snippet}
	</PageHeader>

	{#if !partial && (loading || inventoryLoaded)}
		<div class="grid grid-cols-1 gap-4 mb-6 md:grid-cols-3" data-testid={inventoryLoaded ? 'inventory-totals' : undefined}>
			<StatTile label={t('buckets.adminPage.bucketCount')} value={inventoryLoaded ? account.container_count : undefined} {loading} accent="admin-tone" />
			<StatTile label={t('buckets.adminPage.objectCount')} value={inventoryLoaded ? account.object_count : undefined} {loading} accent="admin-tone" />
			<StatTile label={t('buckets.adminPage.usage')} value={inventoryLoaded ? account.bytes_used : undefined} format={bytes => formatStorage(bytes / 1_000_000_000)} {loading} accent="admin-tone" />
		</div>
	{/if}

	<Alert tone="info">{t('buckets.adminPage.projectActionsOnly')}</Alert>
	{#if partial}
		<Alert tone="warning" class="mt-3">{t('buckets.adminPage.partial', { unavailable: unavailableAccounts.length, total: queriedProjects })}</Alert>
		<details class="my-3 rounded-lg border border-line p-3">
			<summary class="cursor-pointer text-sm text-ink-1">{t('buckets.adminPage.unavailableAccounts')}</summary>
			<ul class="mt-3 max-h-64 space-y-2 overflow-y-auto text-sm text-ink-2">
				{#each unavailableAccounts as account (account.project_id)}
					<li class="break-words">{account.project_name} · <code class="break-all">{account.project_id}</code> · {t(`buckets.adminPage.accountReason.${account.reason}`)}</li>
				{/each}
			</ul>
		</details>
	{/if}

	{#if unprovisionedAccounts.length > 0}
		<details class="my-3 rounded-lg border border-line p-3">
			<summary class="cursor-pointer text-sm text-ink-2">{t('buckets.adminPage.unprovisionedAccounts', { count: unprovisionedAccounts.length })}</summary>
			<ul class="mt-3 max-h-64 space-y-2 overflow-y-auto text-sm text-ink-2">
				{#each unprovisionedAccounts as account (account.project_id)}
					<li class="break-words">{account.project_name} · <code class="break-all">{account.project_id}</code></li>
				{/each}
			</ul>
		</details>
	{/if}

	{#if inventoryError && inventoryLoaded}<Alert tone="warning">{inventoryError} · {tc('table.lastSuccessfulRead')}</Alert>{/if}
	<BucketTable placeholder={containers.length === 0 ? listPlaceholder : undefined} {containers} arrivals={bucketArrivals} deletingId={deleting} {refreshing} {canDelete} onDelete={deleteContainer} tourDeleteKey={createdBucketKey} />
		{#if containers.some((c) => c.is_quarantine)}
			<QuarantineNotice />
		{/if}
		{#if containers.some((c) => c.is_trash || c.is_deleted)}
			<div data-tour={createdBucketDeleted ? 'admin-object-storage-deleted' : undefined}><TrashNotice /></div>
		{/if}
</PageShell>
