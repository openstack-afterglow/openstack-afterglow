<script lang="ts">
	import { t } from '$lib/i18n/ns/admin-compute';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
	import { onDestroy, untrack } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { api as baseApi, ApiError } from '$lib/api/client';
	import { createAdminInventoryApi } from '$lib/api/adminInventoryScope';
	const api = createAdminInventoryApi(baseApi);
	onDestroy(api.dispose);
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { toast } from '$lib/stores/toast';
	import { projectNames } from '$lib/stores/projectNames';
	import { createImageCatalog, currentImagesByReference, imageReferenceParts } from '$lib/stores/imageCatalog.svelte';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import SlidePanel from '$lib/components/SlidePanel.svelte';
	import ImageUploadModal from '$lib/components/ImageUploadModal.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import ImageCatalogToolbar, { type CatalogViewMode } from '$lib/components/dashboard/images/ImageCatalogToolbar.svelte';
	import ImageRepositoryCard from '$lib/components/dashboard/images/ImageRepositoryCard.svelte';
	import AdminImagesTable from '$lib/components/admin/images/AdminImagesTable.svelte';
	import ImageEditModal from '$lib/components/admin/images/ImageEditModal.svelte';
	import { Alert, Button, Card, EmptyState, Field, PageHeader, PageShell, Pagination, ResourceToolbar, SelectInput } from '$lib/components/ui';
	import type { AdminImage, PagedResponse } from '$lib/types/adminImage';

	let images = $state<AdminImage[]>([]);
	let loading = $state(true), refreshing = $state(false), error = $state('');
	let pageSize = $state('12'), page = $state(1);
	let viewMode = $state<CatalogViewMode>('repositories');
	let selectedRepository = $state<string | null>(null);
	let selectedImageId = $state<string | null>(null);
	let showUploadModal = $state(false);
	let editTarget = $state<AdminImage | null>(null);
	let editForm = $state({ name: '', os_distro: '', visibility: 'private' });
	let editing = $state(false), editError = $state('');
	let togglingId = $state<string | null>(null), verifyingId = $state<string | null>(null);
	let deletingId = $state<string | null>(null);
	let loadGeneration = 0;
	let loadedProject: string | undefined;

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);
	const catalog = createImageCatalog(() => images, () => images);
	const currentImageIds = $derived(new Set([...currentImagesByReference(images).values()].map((image) => image.id)));
	const selectedGroup = $derived(catalog.allRepositoryGroups.find((group) => group.repository === selectedRepository) ?? null);
	const showingRepositories = $derived(viewMode === 'repositories' && selectedRepository === null);
	const tagImages = $derived(selectedRepository ? catalog.filteredImages.filter(image => imageReferenceParts(image).repository === selectedRepository) : catalog.filteredImages);
	const resultCount = $derived(showingRepositories ? catalog.repositoryGroups.length : tagImages.length);
	const totalPages = $derived(Math.max(1, Math.ceil(resultCount / Number(pageSize))));
	const currentPage = $derived(Math.min(page, totalPages));
	const offset = $derived((currentPage - 1) * Number(pageSize));
	const pageGroups = $derived(catalog.repositoryGroups.slice(offset, offset + Number(pageSize)));
	const pageImages = $derived(tagImages.slice(offset, offset + Number(pageSize)));
	const verificationUnavailable = $derived(images.some((image) => image.verification_status === 'unavailable'));

	$effect(() => {
		// Filter/view changes reset UI pagination; background refresh keeps the current page.
		void [catalog.searchQuery, catalog.view.sort, catalog.view.filters, viewMode, selectedRepository, pageSize];
		page = 1;
	});

	async function load(forceRefresh = false) {
		const generation = ++loadGeneration;
		const requestToken = token, requestProjectId = projectId;
		const owns = () => generation === loadGeneration && token === requestToken && projectId === requestProjectId;
		if (images.length === 0) loading = true; else refreshing = true;
		error = '';
		try {
			// Group only a complete catalog: marker boundaries must never split repositories.
			const collected = new Map<string, AdminImage>();
			const markers = new Set<string>();
			let marker: string | null = null;
			do {
				const params = new URLSearchParams({ limit: '100' });
				if (marker) params.set('marker', marker);
				const response: PagedResponse<AdminImage> = await api.get(
					`/api/v1/admin/images?${params}`, requestToken, requestProjectId, { refresh: forceRefresh },
				);
				if (!owns()) return;
				for (const image of response.items) collected.set(image.id, image);
				marker = response.next_marker;
				if (marker && markers.has(marker)) throw new Error(t('images.load.nextPageFailed'));
				if (marker) markers.add(marker);
			} while (marker);
			images = [...collected.values()];
			if (selectedImageId && !collected.has(selectedImageId)) selectedImageId = null;
		} catch (e) {
			if (owns()) error = e instanceof Error ? e.message : t('images.load.failed');
		} finally {
			if (owns()) { loading = false; refreshing = false; }
		}
	}

	function changeViewMode(mode: CatalogViewMode) {
		viewMode = mode;
		selectedRepository = null;
	}
	function openEdit(img: AdminImage) {
		editTarget = img;
		editForm = { name: img.name, os_distro: img.os_distro || '', visibility: img.visibility };
		editError = '';
	}
	async function saveEdit() {
		if (!editTarget) return;
		editing = true; editError = '';
		try {
			await api.patch(`/api/v1/admin/images/${editTarget.id}`, {
				name: editForm.name || undefined, os_distro: editForm.os_distro || undefined, visibility: editForm.visibility || undefined,
			}, token, projectId);
			editTarget = null;
			await load(true);
		} catch (e) { editError = e instanceof ApiError ? e.message : t('images.edit.failed'); }
		finally { editing = false; }
	}
	async function deleteImage(img: AdminImage) {
		if (!await confirmDialog(t('images.delete.confirm', { name: img.name, id: img.id }))) return;
		deletingId = img.id;
		try {
			await api.delete(`/api/v1/admin/images/${img.id}`, token, projectId);
			await load(true);
		} catch (e) { if (api.isCurrent()) toast.error(t('images.delete.failed', { error: e instanceof Error ? e.message : String(e) })); }
		finally { deletingId = null; }
	}
	async function toggleActivation(img: AdminImage) {
		togglingId = img.id;
		try {
			await api.post(`/api/v1/admin/images/${img.id}/${img.status === 'active' ? 'deactivate' : 'reactivate'}`, {}, token, projectId);
			await load(true);
		} catch (e) { if (api.isCurrent()) toast.error(t('images.activation.failed', { error: e instanceof Error ? e.message : String(e) })); }
		finally { togglingId = null; }
	}
	async function toggleVerification(img: AdminImage) {
		const verified = img.verification_status !== 'verified';
		verifyingId = img.id;
		try {
			await api.put(`/api/v1/admin/images/${img.id}/verification`, { verified }, token, projectId);
			toast.success(verified ? t('images.verification.approved') : t('images.verification.revoked'));
			await load(true);
		} catch (e) { if (api.isCurrent()) toast.error(t('images.verification.failed', { error: e instanceof Error ? e.message : String(e) })); }
		finally { verifyingId = null; }
	}

	const ar = createAutoRefresh(() => load(), {
		storageKey: 'admin-images', defaultInterval: 30, intervalOptions: [15, 30, 60], invokeOnMount: false,
	});
	$effect(() => {
		const currentToken = token, currentProject = projectId;
		untrack(() => {
			loadGeneration += 1;
			if (!currentToken || currentProject !== loadedProject) {
				images = [];
				selectedImageId = null;
				selectedRepository = null;
			}
			loadedProject = currentProject;
			if (!currentToken) { loading = false; return; }
			void load();
			void projectNames.load(currentToken, currentProject);
		});
	});
	onDestroy(() => { loadGeneration += 1; });
</script>

{#snippet loadError()}
	{#if error}
		<Alert tone="danger" title={t('images.load.title')}>{error}
			{#snippet actions()}<Button variant="secondary" size="sm" onclick={() => load(true)}>{t('images.retry')}</Button>{/snippet}
		</Alert>
	{/if}
{/snippet}

{#snippet emptyResults()}
	<EmptyState headline={error ? t('images.empty.unavailable') : images.length ? t('images.empty.noResults') : t('images.empty.noImages')}
		description={images.length ? t('images.empty.filterHelp') : t('images.empty.uploadHelp')} />
{/snippet}

{#snippet imageTableState()}
	{@render loadError()}
	{#if loading}
		<LoadingState variant="surface" />
	{:else if resultCount === 0}
		{@render emptyResults()}
	{/if}
{/snippet}

<PageShell class="space-y-4">
	<div data-tour="admin-images-header">
	<PageHeader breadcrumb={t('images.breadcrumb')} title={t('images.title')}>
		{#snippet actions()}<TutorialStartButton tour="admin-images" /><Button variant="primary" onclick={() => showUploadModal = true}>{t('images.upload')}</Button>{/snippet}
	</PageHeader>
	</div>
	<ResourceToolbar label={t('images.toolbarLabel')}>
		{#snippet filters()}
			<Field label={t('images.pageSize')} for="admin-image-page-size" class="min-w-0 max-w-full w-full md:w-auto">
				<SelectInput id="admin-image-page-size" bind:value={pageSize}>
					{#each [12, 24, 48] as size}<option value={String(size)}>{t('images.pageSizeCount', { count: size })}</option>{/each}
				</SelectInput>
			</Field>
		{/snippet}
		{#snippet actions()}
			<AutoRefreshControl bind:active={ar.active} bind:intervalSeconds={ar.intervalSeconds}
				intervalOptions={ar.intervalOptions} {refreshing} onManualRefresh={() => load(true)} />
		{/snippet}
	</ResourceToolbar>
	{#if showingRepositories}{@render loadError()}{/if}
	{#if verificationUnavailable}<Alert tone="warning">{t('images.verification.unavailable')}</Alert>{/if}
	<ImageCatalogToolbar {catalog} {viewMode} namespace="admin-compute" tourPrefix="admin-images" columnControls={showingRepositories ? 'all' : 'compact'} onViewModeChange={changeViewMode} />
	<div data-tour="admin-images-results">
	{#if showingRepositories && loading}
		<LoadingState variant="surface" />
	{:else}
		<div data-tour={loading ? undefined : 'admin-images-ready'}>
		{#if !loading}<p class="text-xs text-ink-2">{t('images.verification.help')}</p>{/if}
		{#if showingRepositories && resultCount === 0}
			{@render emptyResults()}
		{/if}
			{#if showingRepositories}
				<div class="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-3" aria-label={t('images.repositoryList')}>
					{#each pageGroups as group (group.repository)}
						<ImageRepositoryCard {group} onOpen={() => selectedRepository = group.repository} onOpenTag={(id) => selectedImageId = id} />
					{/each}
				</div>
			{:else}
				{#if selectedRepository}
					<Card padding="lg">
						<Button variant="ghost" size="sm" onclick={() => selectedRepository = null}>{t('images.repositoryBack')}</Button>
						<h2 class="mt-2 break-all font-mono text-base font-semibold text-ink-0">{selectedRepository}</h2>
						{#if selectedGroup}<p class="mt-1 text-xs text-ink-2">{t('images.repositorySummary', { tagCount: selectedGroup.tags.length, uploadCount: selectedGroup.images.length })}</p>{/if}
					</Card>
				{/if}
				<AdminImagesTable images={pageImages} view={catalog.view} {selectedImageId} {togglingId} {verifyingId} {deletingId} {currentImageIds}
					placeholder={error || loading || resultCount === 0 ? imageTableState : undefined}
					onOpenDetail={(img) => selectedImageId = img.id} onEdit={openEdit} onToggleActivation={toggleActivation}
					onDelete={deleteImage} onToggleVerification={toggleVerification} />
			{/if}
		{#if resultCount > 0}
			<Pagination page={currentPage} {totalPages} total={resultCount} pageSize={Number(pageSize)}
				hasPrev={currentPage > 1} hasNext={currentPage < totalPages} note={showingRepositories ? t('images.repositoryNote') : t('images.imageNote')}
				onPrev={() => page = currentPage - 1} onNext={() => page = currentPage + 1} />
		{/if}
		</div>
	{/if}
	</div>
</PageShell>

{#if selectedImageId}
	<SlidePanel onClose={() => selectedImageId = null} ariaLabel={t('images.detailLabel')} width="w-full md:w-[50vw] max-w-2xl">
		{#await import('$lib/components/ImageDetailPanel.svelte')}
			<div class="flex min-h-full flex-col"><LoadingState variant="surface" label={t('images.detailLoading')} /></div>
		{:then { default: Panel }}
			<Panel imageId={selectedImageId} onClose={() => selectedImageId = null} isAdmin={true} onDelete={() => { selectedImageId = null; void load(true); }} />
		{/await}
	</SlidePanel>
{/if}
<ImageEditModal bind:target={editTarget} bind:form={editForm} {editing} {editError} onSave={saveEdit} />
<ImageUploadModal bind:open={showUploadModal} {token} {projectId} onUploaded={() => load(true)} />
