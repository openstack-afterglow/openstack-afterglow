<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
 import { authDisplayContext } from '$lib/stores/authDisplayContext';
 import { intlLocale } from '$lib/i18n/runtime.svelte';
 import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';

	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t } from '$lib/i18n/ns/file-storage';
	import { t as tc } from '$lib/i18n/ns/common';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
  import { toast } from '$lib/stores/toast';
  import { auth } from '$lib/stores/auth';
  import { untrack } from 'svelte';
  import { api, ApiError } from '$lib/api/client';
  import { createSwr } from '$lib/utils/swr.svelte';
  import { apiMut } from '$lib/api/mutations';
  import type { FileStorage } from '$lib/types/fileStorage';
  import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
  import SlidePanel from '$lib/components/SlidePanel.svelte';
  import FileStorageDetailPanel from '$lib/components/FileStorageDetailPanel.svelte';
  import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
  import { createCoalescedRefresh } from '$lib/utils/coalescedRefresh';
  import { createContentRead } from '$lib/utils/contentRead.svelte';
  import FileStorageWizard from '$lib/components/file-storage/wizard/FileStorageWizard.svelte';
  import FileStorageCard from '$lib/components/file-storage/FileStorageCard.svelte';
  import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
  import { createResourceSelection } from '$lib/utils/resourceSelection.svelte';
  import { executeBulkMutations } from '$lib/utils/bulkActions';
  import { Alert, BulkSelectionOverlay, Button, EmptyState, PageHeader, PageShell, ResourceToolbar, SelectionToolbar } from '$lib/components/ui';

  import type { QuotaItem, ManilaFileQuota as Quota } from '$lib/types/quotas';

  const token = $derived($auth.token ?? undefined);
  const projectId = $derived($auth.projectId ?? undefined);

  function prefetchCreateMetadata() {
    void api.prefetch('/api/v1/file-storage/types', token, projectId);
    void api.prefetch('/api/v1/share-networks', token, projectId);
  }

  let fileStorages = $state<FileStorage[]>([]);
  let loading = $state(true);
  let refreshing = $state(false);
  let error = $state('');
  let deleting = $state<string | null>(null);
  let copiedExport = $state<string | null>(null);

  let selectedId = $state<string | null>(null);
  let showWizard = $state(false);
  // Only the share created in this page session gets the tutorial delete anchor.
  let lastCreatedId = $state<string | null>(null);
  const selection = createResourceSelection();
  let search = $state('');
 const columns = $derived<TableColumn<FileStorage>[]>([
  { key: 'name', label: t('networkTable.name'), value: row => row.name },
  { key: 'status', label: t('info.status'), value: row => row.status },
  { key: 'size', label: t('info.size'), value: row => row.size },
  { key: 'protocol', label: t('info.protocol'), value: row => row.share_proto },
  { key: 'type', label: t('info.shareType'), value: row => row.share_type_name },
  { key: 'created', label: t('info.createdAt'), value: row => row.created_at },
 ]);
 const view = createTableView({ locale: intlLocale,rows: () => fileStorages, columns: () => columns, search: () => search, searchable: row => [row.name, row.id, row.status, row.share_proto, row.share_type_name, row.library_name].map(value => String(value ?? ''))});
 const selectableIds = $derived(new Set(view.rows.map((storage) => storage.id)));
  let bulkBusy = $state(false);
 $effect(() => { const ids = selectableIds; untrack(() => selection.retain(ids)); });

  function openDetailPanel(id: string) {
    selectedId = id;
    history.pushState({ fileStorageId: id }, '', `/dashboard/file-storage/${id}`);
  }

  function closeDetailPanel() {
    selectedId = null;
    history.pushState({}, '', '/dashboard/file-storage');
  }

  const { swrGet, swrSet } = createSwr(() => $auth.projectId);

  async function fetchFileStorages(opts?: { refresh?: boolean }) {
    const path = '/api/v1/file-storage';
    const cached = swrGet<FileStorage[]>(path);
    if (cached && fileStorages.length === 0) fileStorages = cached;
    try {
      fileStorages = await api.get<FileStorage[]>(path, token, projectId, opts);
      selection.retain(fileStorages.map((storage) => storage.id));
      swrSet(path, fileStorages);
      error = '';
    } catch (e) {
      error = e instanceof ApiError ? t('errors.loadWithStatus', { status: e.status }) : t('errors.server');
    } finally {
      loading = false;
    }
  }

  // Quota has its own queue so that it cannot delay the list, and keeps its value when a refresh fails.
  const quotaRead = createContentRead(
    () => $authDisplayContext,
    () => api.get<Quota>('/api/v1/file-storage/quota', token, projectId),
  );
  const quota = $derived(quotaRead.value ?? null);
  $effect(() => () => quotaRead.reset());

  async function copyExportPath(path: string, id: string) {
    await navigator.clipboard.writeText(path);
    copiedExport = id;
    setTimeout(() => (copiedExport = null), 2000);
  }

  async function deleteFileStorage(id: string, name: string) {
    if (!await confirmDialog(t('list.deleteConfirm', { name: name || id.slice(0, 8) }))) return;
    deleting = id;
    try {
      await apiMut(t('list.deleteLabel'), () => api.delete(`/api/v1/file-storage/${id}`, token, projectId));
      await refresh.invalidate();
    } catch {
      // error toast shown by apiMut
    } finally { deleting = null; }
  }

  async function bulkDelete() {
    const ids = [...selection.ids];
    const tokenSnapshot = $auth.token ?? undefined;
    const projectSnapshot = $auth.projectId ?? undefined;
    if (ids.length === 0 || !await confirmDialog(t('list.bulkDeleteConfirm', { count: ids.length }))) return;
    bulkBusy = true;
    try {
      const results = await executeBulkMutations(ids, (id) => api.delete(`/api/v1/file-storage/${id}`, tokenSnapshot, projectSnapshot));
      const successful = results.filter((result) => result.ok).map((result) => result.id);
      const failed = results.length - successful.length;
      if (successful.length) toast.success(t('bulk.deleteSuccess', { count: successful.length }));
      if (failed) toast.error(t('bulk.deleteFailed', { count: failed }));
      if ($auth.projectId === projectSnapshot) {
        selection.remove(successful);
        await refresh.invalidate();
      }
    } finally { bulkBusy = false; }
  }

  async function forceRefresh() {
    refreshing = true;
    try { await refresh.run(true); }
    finally { refreshing = false; }
  }

  const refresh = createCoalescedRefresh(async (force) => {
    if (selectedId && !force) return;
    void (force ? quotaRead.invalidate().catch(() => {}) : quotaRead.run());
    await fetchFileStorages(force ? { refresh: true } : undefined);
  });
  $effect(() => () => refresh.dispose());

  const ar = createAutoRefresh(() => refresh.run(false), {
    storageKey: 'dashboard-file-storage-list',
    defaultActive: true,
    defaultInterval: 15,
    intervalOptions: [10, 15, 30, 60],
    invokeOnMount: false,
  });

  $effect(() => {
    const pid = $auth.projectId;
    untrack(() => {
      selection.clear();
      lastCreatedId = null;
      if (!pid) return;
      void refresh.run();
    });
  });
 let viewOwner = '';
 $effect(() => authDisplayContext.subscribe(({ key }) => {
  if (viewOwner === key) return;
  viewOwner = key;
  untrack(() => { search = ''; view.reset(); });
 }));
</script>

<FileStorageWizard
  bind:open={showWizard}
  onCreated={(created) => { lastCreatedId = created.id; void refresh.invalidate(); }}
/>

<PageShell class="bulk-selection-page space-y-4">
  <PageHeader breadcrumb={t('list.breadcrumb')} title={t('list.title')}>
    {#snippet actions()}
      <TutorialStartButton tour="file-storage" compactOnMobile />
      <Button onclick={() => (showWizard = true)} onintent={prefetchCreateMetadata} variant="primary" dataTour="file-storage-create-open">{t('list.createAction')}</Button>
    {/snippet}
  </PageHeader>
  <ResourceToolbar label={t('list.toolbar')}>
 {#snippet filters()}<TableControls {view} id="file-storage-search" bind:search />{/snippet}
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

  {#if !loading && fileStorages.length > 0 && view.rows.length === 0}<p role="status" class="py-4 text-sm text-ink-2">{tc('table.noMatches')}</p>{/if}
  {#if error}<Alert tone="danger">{error}</Alert>{/if}

  <div data-tour="file-storage-list" class="space-y-4">
  {#if loading}
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
      <div class="min-h-40 rounded-xl border border-line-2 bg-surface-base">
        <LoadingState variant="section" label={tc('state.loadingNamed', { name: t('list.title') })} />
      </div>
    </div>
  {:else if fileStorages.length === 0}
    <EmptyState headline={t('list.empty')} description={t('list.emptyDescription')}>
      {#snippet cta()}<Button onclick={() => (showWizard = true)} variant="primary">{t('list.createCta')}</Button>{/snippet}
    </EmptyState>
  {:else}
    <SelectionToolbar label={t('list.title')} ariaLabel={t('list.selectAll')} checked={selectableIds.size > 0 && [...selectableIds].every((id) => selection.has(id))} indeterminate={selection.count > 0 && ![...selectableIds].every((id) => selection.has(id))} selectedCount={selection.count} disabled={bulkBusy} onToggle={() => selection.toggleAll(selectableIds)} />
    <div class="motion-stagger mt-3 grid grid-cols-1 sm:grid-cols-2 gap-3.5">
      {#each view.rows as fs (fs.id)}
        <FileStorageCard
          {fs}
          quotaLimit={quota?.gigabytes?.limit ?? 0}
          {copiedExport}
          {deleting}
          tourDelete={fs.id === lastCreatedId && (fs.status === 'available' || fs.status === 'error')}
          selected={selection.has(fs.id)}
          selectionDisabled={bulkBusy}
          onToggleSelect={() => selection.toggle(fs.id)}
          onOpenDetail={openDetailPanel}
          onCopyExport={copyExportPath}
          onDelete={deleteFileStorage}
        />
      {/each}
    </div>
  {/if}
  </div>
  <BulkSelectionOverlay count={selection.count} ariaLabel={t('list.bulkActions')} actions={[{ key: 'delete', label: t('actions.delete'), tone: 'danger', onAction: bulkDelete }]} busy={bulkBusy} onClear={() => selection.clear()} />
</PageShell>

{#if selectedId}
  <SlidePanel onClose={closeDetailPanel} ariaLabel={t('list.detailLabel')} width="w-full md:w-[60vw] max-w-2xl">
    <FileStorageDetailPanel
      fileStorageId={selectedId}
      onClose={closeDetailPanel}
      onDeleted={() => { closeDetailPanel(); void refresh.invalidate(); }}
    />
  </SlidePanel>
{/if}
