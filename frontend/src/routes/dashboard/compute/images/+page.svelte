<script lang="ts">
  import Card from '$lib/components/ui/Card.svelte';
  import ContentSlot from '$lib/components/ui/ContentSlot.svelte';
	import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
	import { t as tl } from '$lib/i18n/ns/common';
  import { t } from '$lib/i18n/ns/images-keys';
  import { untrack } from 'svelte';
  import { auth } from '$lib/stores/auth';
  import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
  import { createImagesController } from '$lib/stores/imagesController.svelte';
  import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
  import ImageDetailPanel from '$lib/components/ImageDetailPanel.svelte';
  import ImageUploadModal from '$lib/components/ImageUploadModal.svelte';
  import P2vImportModal, { type P2vImportedImage } from '$lib/components/dashboard/images/P2vImportModal.svelte';
  import SlidePanel from '$lib/components/SlidePanel.svelte';
  import ImageCatalogToolbar, { type CatalogViewMode } from '$lib/components/dashboard/images/ImageCatalogToolbar.svelte';
  import ImageRepositoryCard from '$lib/components/dashboard/images/ImageRepositoryCard.svelte';
  import ImageRepositoryDetail from '$lib/components/dashboard/images/ImageRepositoryDetail.svelte';
  import ImageCard from '$lib/components/dashboard/images/ImageCard.svelte';
  import ImageEditModal from '$lib/components/dashboard/images/ImageEditModal.svelte';
  import ImageDropOverlay from '$lib/components/dashboard/images/ImageDropOverlay.svelte';
  import { confirmDialog } from '$lib/stores/confirm.svelte';
  import { toast } from '$lib/stores/toast';
  import { openWizard } from '$lib/stores/wizard';
  import { partitionBulkIds } from '$lib/utils/bulkActions';
  import { Alert, BulkSelectionOverlay, Button, EmptyState, PageHeader, PageShell, ResourceToolbar, SelectionToolbar } from '$lib/components/ui';

  const viewOwner = $derived(JSON.stringify([$auth.sessionId, $auth.userId, $auth.identityDomainId, $auth.domainId, $auth.projectId, !!$auth.token, $auth.isSystemAdmin, $auth.isDomainManager, $auth.canWrite, ($auth.roles ?? []).toSorted()]));
  const ctrl = createImagesController({
    token: () => $auth.token ?? undefined,
    projectId: () => $auth.projectId ?? undefined,
    viewOwner: () => viewOwner,
  });
  let showP2vModal = $state(false);
  let p2vImported = $state<P2vImportedImage | null>(null);
  let viewMode = $state<CatalogViewMode>('repositories');
  let selectedRepository = $state<string | null>(null);
  const selectedRepositoryGroup = $derived(
    ctrl.allRepositoryGroups.find((group) => group.repository === selectedRepository) ?? null
  );
  const currentImageIds = $derived(new Set(ctrl.allRepositoryGroups.flatMap((group) => group.tags.map((version) => version.current.id))));

  function onP2vImported(image: P2vImportedImage) {
    if (image.projectId !== $auth.projectId) return;
    p2vImported = image;
    void ctrl.fetchImages({ refresh: true });
  }

  function createVmFromImport(image: P2vImportedImage) {
    openWizard({
      prefill: { step: 2, bootSource: 'image', imageId: image.id, imageName: image.name, bootVolumeId: null, bootVolumeName: null },
    });
    p2vImported = null;
  }

  function changeViewMode(mode: CatalogViewMode) {
    viewMode = mode;
    selectedRepository = null;
    ctrl.selection.clear();
  }

  function openRepository(repository: string) {
    ctrl.repositoryState(repository);
    selectedRepository = repository;
    ctrl.selection.clear();
  }

  function openRepositoryTag(imageId: string) {
    ctrl.openImagePanel(imageId);
  }

  $effect(() => {
    void viewOwner;
    untrack(() => { p2vImported = null; showP2vModal = false; selectedRepository = null; });
  });

  const ar = createAutoRefresh(() => ctrl.fetchImages(), {
    storageKey: 'dashboard-compute-images',
    invokeOnMount: false,
    defaultActive: true,
    defaultInterval: 60,
    intervalOptions: [10, 15, 30, 60],
  });

  const ownedImageIds = $derived(new Set(
    ctrl.filteredImages
      .filter((image) => image.owner === $auth.projectId)
      .map((image) => image.id),
  ));
  const selectedImageIds = $derived([...ctrl.selection.ids]);
  const allOwnedSelected = $derived(
    ownedImageIds.size > 0 && [...ownedImageIds].every((id) => ctrl.selection.has(id)),
  );
  const activatable = $derived(partitionBulkIds(
    selectedImageIds,
    ctrl.filteredImages.filter((image) => image.status === 'deactivated').map((image) => image.id),
  ));
  const deactivatable = $derived(partitionBulkIds(
    selectedImageIds,
    ctrl.filteredImages.filter((image) => image.status === 'active').map((image) => image.id),
  ));

  async function bulkAction(action: 'activate' | 'deactivate' | 'delete') {
    const candidates = action === 'activate'
      ? activatable
      : action === 'deactivate'
        ? deactivatable
        : { eligible: selectedImageIds, skipped: [] };
    if (candidates.eligible.length === 0) return;

    if (action === 'delete' || candidates.skipped.length > 0) {
      const prompt = t(action === 'delete' ? 'imagesPage.bulk.deleteConfirm' : 'imagesPage.bulk.stateConfirm', {
        count: candidates.eligible.length,
        skipped: candidates.skipped.length,
        action,
      });
      if (!await confirmDialog(prompt)) return;
    }

    const results = await ctrl.executeBulkAction(action, [...candidates.eligible]);
    const successCount = results.filter((result) => result.ok).length;
    const failureCount = results.length - successCount;
    if (successCount > 0) toast.success(t('imagesPage.bulk.success', { count: successCount, action }));
    if (failureCount > 0) toast.error(t('imagesPage.bulk.failed', { count: failureCount, action }));
    if (candidates.skipped.length > 0) {
      toast.warning(t('imagesPage.bulk.skipped', { count: candidates.skipped.length, action }));
    }
  }

  $effect(() => {
    const pid = $auth.projectId;
    const token = $auth.token;
    untrack(() => {
      ctrl.selection.clear();
      ctrl.loading = true;
      if (!pid || !token) return;
      void ctrl.fetchImages();
    });
  });

  $effect(() => {
    const visibleOwnedIds = ownedImageIds;
    untrack(() => ctrl.selection.retain(visibleOwnedIds));
  });
</script>

<ImageEditModal
  target={ctrl.editTarget}
  onClose={() => ctrl.editTarget = null}
  onSaved={(updated) => ctrl.updateImage(updated)}
/>

<ImageDropOverlay onFile={(f) => { ctrl.uploadInitialFile = f; ctrl.showUploadModal = true; }} />

<PageShell class="bulk-selection-page space-y-4">
  <div data-tour="images-header">
  <PageHeader breadcrumb={t('imagesPage.breadcrumb')} title={t('imagesPage.title')}>
    {#snippet actions()}
      <TutorialStartButton tour="images" />
      <Button onclick={() => { showP2vModal = true; }} variant="secondary">
        {t('imagesPage.importP2v')}
      </Button>
      <Button onclick={() => { ctrl.uploadInitialFile = null; ctrl.showUploadModal = true; }} variant="primary">
        {t('imagesPage.upload')}
      </Button>
    {/snippet}
  </PageHeader>
  </div>
  <ResourceToolbar label={t('imagesPage.toolbar')}>
    {#snippet actions()}
      <AutoRefreshControl
        bind:active={ar.active}
        bind:intervalSeconds={ar.intervalSeconds}
        intervalOptions={ar.intervalOptions}
        refreshing={ctrl.refreshing}
        onManualRefresh={ctrl.forceRefresh}
      />
    {/snippet}
  </ResourceToolbar>

  {#if p2vImported}
    {@const imported = p2vImported}
    <Alert tone="success" title={t('p2vImport.ready.title', { name: imported.name })}>
      {t('p2vImport.ready.body')}
      {#snippet actions()}
        <Button size="sm" variant="secondary" onclick={() => { p2vImported = null; }}>{t('p2vImport.ready.dismiss')}</Button>
        <Button size="sm" onclick={() => createVmFromImport(imported)}>{t('p2vImport.ready.createVm')}</Button>
      {/snippet}
    </Alert>
  {/if}

  {#if ctrl.error}<Alert tone="danger">{ctrl.error}</Alert>{/if}

    {#if !selectedRepository}<ImageCatalogToolbar catalog={ctrl.catalog} {viewMode} onViewModeChange={changeViewMode} />{/if}
    <div data-tour="images-results">
    <div data-tour="images-ready">
    {#if selectedRepository}
      {#key selectedRepository}
      <ImageRepositoryDetail
        group={selectedRepositoryGroup}
        repository={selectedRepository}
        state={ctrl.repositoryStates[selectedRepository]}
        onBack={() => selectedRepository = null}
        onOpenTag={openRepositoryTag}
      />
      {/key}
    {:else if ctrl.loading}
      <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
        <Card surface="raised" padding="lg">
          <ContentSlot loading minBlockSize="9rem" label={tl('state.loadingNamed', { name: t('imagesPage.title') })} />
        </Card>
      </div>
    {:else if ctrl.filteredImages.length === 0}
      <EmptyState
        headline={ctrl.images.length === 0 ? t('imagesPage.empty.title') : t('imagesPage.noResults.title')}
        description={ctrl.images.length > 0 ? t('imagesPage.noResults.description') : t('imagesPage.empty.description')}
      />
    {:else if viewMode === 'repositories'}
      <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
        {#each ctrl.repositoryGroups as group (group.repository)}
          <ImageRepositoryCard
            {group}
            onOpen={() => openRepository(group.repository)}
            onOpenTag={openRepositoryTag}
          />
        {/each}
      </div>
    {:else}
      <div class="mb-3">
        <SelectionToolbar
          label={t('imagesPage.tags')}
          ariaLabel={t('imagesPage.selectAllTags')}
          checked={allOwnedSelected}
          indeterminate={selectedImageIds.length > 0 && !allOwnedSelected}
          selectedCount={ctrl.selection.count}
          disabled={ctrl.bulkActioning || ownedImageIds.size === 0}
          onToggle={() => ctrl.selection.toggleAll(ownedImageIds)}
        />
      </div>
      <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
        {#each ctrl.filteredImages as img (img.id)}
          <ImageCard
            {img}
            current={currentImageIds.has(img.id)}
            isOwner={img.owner === $auth.projectId}
            toggling={ctrl.togglingId === img.id}
            deleting={ctrl.deleting === img.id}
            selected={ctrl.selection.has(img.id)}
            selectable={img.owner === $auth.projectId}
            selectionDisabled={ctrl.bulkActioning}
            onSelect={ctrl.openImagePanel}
            onToggleSelect={() => ctrl.selection.toggle(img.id)}
            onToggleActivation={ctrl.toggleActivation}
            onEdit={(i) => ctrl.editTarget = i}
            onDelete={ctrl.deleteImage}
          />
        {/each}
      </div>
    {/if}
    </div>
    </div>
  {#if viewMode === 'tags' && !selectedRepositoryGroup}
  <BulkSelectionOverlay
    count={ctrl.selection.count}
    ariaLabel={t('imagesPage.bulk.ariaLabel')}
    actions={[
      {
        key: 'activate',
        label: t('imagesPage.bulk.activate'),
        tone: 'success',
        disabled: activatable.eligible.length === 0,
        onAction: () => bulkAction('activate'),
      },
      {
        key: 'deactivate',
        label: t('imagesPage.bulk.deactivate'),
        tone: 'warning',
        disabled: deactivatable.eligible.length === 0,
        onAction: () => bulkAction('deactivate'),
      },
      {
        key: 'delete',
        label: t('imagesPage.bulk.delete'),
        tone: 'danger',
        disabled: selectedImageIds.length === 0,
        onAction: () => bulkAction('delete'),
      },
    ]}
    busy={ctrl.bulkActioning}
    onClear={() => ctrl.selection.clear()}
  />
  {/if}
</PageShell>

<P2vImportModal
  bind:open={showP2vModal}
  token={$auth.token ?? undefined}
  projectId={$auth.projectId ?? undefined}
  onImported={onP2vImported}
/>

<ImageUploadModal
  bind:open={ctrl.showUploadModal}
  token={$auth.token ?? undefined}
  projectId={$auth.projectId ?? undefined}
  initialFile={ctrl.uploadInitialFile}
  onUploaded={() => ctrl.fetchImages({ refresh: true })}
  onClose={() => { ctrl.uploadInitialFile = null; }}
/>

{#if ctrl.selectedImageId}
  <SlidePanel onClose={ctrl.closeImagePanel} ariaLabel={t('imagesPage.detail')} width="w-full md:w-[60vw] max-w-2xl">
    <ImageDetailPanel
      imageId={ctrl.selectedImageId}
      onClose={ctrl.closeImagePanel}
      onDelete={ctrl.handleImageDeleted}
    />
  </SlidePanel>
{/if}
