<script lang="ts">
	import { t as tl } from '$lib/i18n/ns/common';
  import PageShell from '$lib/components/ui/PageShell.svelte';
  import { t } from '$lib/i18n/ns/file-storage';
  import { untrack } from 'svelte';
  import { auth } from '$lib/stores/auth';
  import { api, ApiError } from '$lib/api/client';
  import type { FileStorage } from '$lib/types/fileStorage';
  import type { LibraryConfig } from '$lib/types/library';
  import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
  import { createContentRead } from '$lib/utils/contentRead.svelte';
  import { authDisplayContext } from '$lib/stores/authDisplayContext';
  import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import PageHeader from '$lib/components/ui/PageHeader.svelte';
  import Alert from '$lib/components/ui/Alert.svelte';
  import PrebuiltLibraryGrid from '$lib/components/file-storage/manage/PrebuiltLibraryGrid.svelte';
  import FileStorageManageGrid from '$lib/components/file-storage/manage/FileStorageManageGrid.svelte';

  let building = $state<string | null>(null);
  let error = $state('');
  let message = $state('');
  let autoInstall = $state(true);

  const token = $derived($auth.token ?? undefined);
  const projectId = $derived($auth.projectId ?? undefined);

  // Each inventory owns its queue: a slow catalogue never holds back the storage list or its refresh.
  const storages = createContentRead(
    () => $authDisplayContext,
    (force) => api.get<FileStorage[]>('/api/v1/admin/file-storage', token, projectId, force ? { refresh: true } : undefined),
  );
  const catalogue = createContentRead(
    () => $authDisplayContext,
    (force) => api.get<LibraryConfig[]>('/api/v1/libraries', token, projectId, force ? { refresh: true } : undefined),
  );
  const fileStorages = $derived(storages.value ?? []);
  const libraries = $derived(catalogue.value ?? []);
  const loadError = $derived(
    storages.error === undefined ? ''
      : storages.error instanceof ApiError ? t('manage.loadFailed', { message: storages.error.message }) : t('errors.server'),
  );

  async function buildFileStorage(libId: string) {
    building = libId;
    message = '';
    error = '';
    try {
      const params = new URLSearchParams({ library_id: libId });
      if (autoInstall) params.set('auto_install', 'true');
      const res = await api.post<{ file_storage_id: string; server_id?: string }>(
        `/api/v1/admin/file-storage/build?${params}`, {}, token, projectId
      );
      if (autoInstall && res.server_id) {
        message = t('manage.autoBuildStarted', { shareId: res.file_storage_id, serverId: res.server_id });
      } else {
        message = t('manage.createStarted', { id: res.file_storage_id });
      }
      await Promise.all([storages.invalidate(), catalogue.invalidate()]);
    } catch (e) {
      error = e instanceof ApiError ? t('manage.buildFailed', { message: e.message }) : t('errors.server');
    } finally {
      building = null;
    }
  }

  function refreshAll(force: boolean) {
    void storages.run(force);
    void catalogue.run(force);
  }
  $effect(() => () => { storages.reset(); catalogue.reset(); });

  $effect(() => {
    if (!$authDisplayContext.ready) return;
    void $authDisplayContext.key;
    untrack(() => { error = ''; message = ''; refreshAll(false); });
  });

  const ar = createAutoRefresh(async () => refreshAll(false), {
    storageKey: 'dashboard-file-storage',
    defaultActive: true,
    defaultInterval: 30,
    intervalOptions: [15, 30, 60],
    invokeOnMount: false
  });
</script>

<PageShell>
  <PageHeader breadcrumb={t('manage.breadcrumb')} title={t('manage.title')} subtitle={t('manage.subtitle')}>
    {#snippet actions()}
      <label class="flex items-center gap-2 text-xs text-ink-2 cursor-pointer">
        <input type="checkbox" bind:checked={autoInstall} class="rounded border-line-2 bg-surface-sunken text-warm-text focus:ring-line-2 focus:ring-offset-0" />
        {t('manage.autoInstall')}
      </label>
      <AutoRefreshControl
        bind:active={ar.active}
        bind:intervalSeconds={ar.intervalSeconds}
        intervalOptions={ar.intervalOptions}
        refreshing={storages.pending}
        onManualRefresh={() => refreshAll(true)}
      />
    {/snippet}
  </PageHeader>

  {#if loadError}
    <Alert tone="danger" class="mb-4">{loadError}</Alert>
  {/if}
  {#if error}
    <Alert tone="danger" class="mb-4">{error}</Alert>
  {/if}
  {#if message}
    <Alert tone="success" class="mb-4">{message}</Alert>
  {/if}

  <div class="mb-8">
    <h2 class="text-base font-semibold text-ink-0 mb-3">{t('manage.prebuiltStatus')}</h2>
    {#if storages.loading || catalogue.loading}
      <div class="min-h-40 rounded-xl border border-line-2 bg-surface-base" data-loading="prebuilt">
        <LoadingState variant="section" label={tl('state.loadingNamed', { name: t('manage.prebuiltStatus') })} />
      </div>
    {:else if storages.value !== undefined}
      <!-- Build state needs the storage inventory; without it a build button could create a duplicate. -->
      <PrebuiltLibraryGrid {libraries} {fileStorages} {building} onBuild={buildFileStorage} />
    {/if}
  </div>

  <div class="flex items-center justify-between mb-3">
    <h2 class="text-base font-semibold text-ink-0">{t('manage.allStorages')}</h2>
  </div>
  {#if storages.loading}
    <div class="min-h-40 rounded-xl border border-line-2 bg-surface-base" data-loading="storages">
      <LoadingState variant="table" label={tl('state.loadingNamed', { name: t('manage.allStorages') })} />
    </div>
  {:else if storages.value !== undefined}
    {#if fileStorages.length === 0}
      <div class="text-ink-2 text-sm py-8 text-center">{t('list.empty')}</div>
    {/if}
    <FileStorageManageGrid {fileStorages} />
  {/if}
</PageShell>
