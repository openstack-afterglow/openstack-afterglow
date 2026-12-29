<script lang="ts">
	import { t as tl } from '$lib/i18n/ns/common';
  import { t } from '$lib/i18n/ns/containers-shell';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
  import { onDestroy, untrack } from 'svelte';
  import { derived } from 'svelte/store';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { auth } from '$lib/stores/auth';
  import { api, ApiError } from '$lib/api/client';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import { createCoalescedRefresh } from '$lib/utils/coalescedRefresh';
  import { createDetailReadScope, type DetailReadScope } from '$lib/utils/detailReadScope';
  import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
  import type { Cluster, StackResource, StackEvent } from '$lib/types/cluster';
  import ClusterHeader from '$lib/components/dashboard/containers/clusters/id/ClusterHeader.svelte';
  import ClusterProgressBar from '$lib/components/dashboard/containers/clusters/id/ClusterProgressBar.svelte';
  import ClusterDetailGrid from '$lib/components/dashboard/containers/clusters/id/ClusterDetailGrid.svelte';
  import ClusterResourcesTab from '$lib/components/dashboard/containers/clusters/id/ClusterResourcesTab.svelte';
  import ClusterEventsTab from '$lib/components/dashboard/containers/clusters/id/ClusterEventsTab.svelte';
  import { toast } from '$lib/stores/toast';
  import { Alert, Card, PageShell, Tabs } from '$lib/components/ui';
  import { intlLocale } from '$lib/i18n/runtime.svelte';
  import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';

  type Tab = 'detail' | 'resources' | 'events';
  let activeTab = $state<Tab>('detail');

  let cluster = $state<Cluster | null>(null);
  let resources = $state<StackResource[]>([]);
  let events = $state<StackEvent[]>([]);
  let resourcesSearch = $state('');
  let eventsSearch = $state('');
  const resourceColumns = (): TableColumn<StackResource>[] => [
    { key: 'resource_name', label: t('clusters.resources.name'), value: row => row.resource_name },
    { key: 'resource_type', label: t('clusters.resources.type'), value: row => row.resource_type },
    { key: 'physical_resource_id', label: t('clusters.resources.physicalId'), value: row => row.physical_resource_id || null },
    { key: 'resource_status', label: t('clusters.resources.status'), value: row => row.resource_status },
    { key: 'created_at', label: t('clusters.resources.createdAt'), value: row => row.created_at },
  ];
  const eventColumns = (): TableColumn<StackEvent>[] => [
    { key: 'event_time', label: t('clusters.events.time'), value: row => row.event_time },
    { key: 'resource_name', label: t('clusters.events.resource'), value: row => row.resource_name },
    { key: 'resource_status', label: t('clusters.events.status'), value: row => row.resource_status },
    { key: 'resource_status_reason', label: t('clusters.events.reason'), value: row => row.resource_status_reason },
  ];
  const resourcesView = createTableView({ rows: () => resources, columns: resourceColumns,
    search: () => resourcesSearch, locale: intlLocale,
    searchable: row => [row.resource_name, row.resource_type, row.physical_resource_id, row.resource_status, row.resource_status_reason, row.created_at].map(value => value ?? '') });
  const eventsView = createTableView({ rows: () => events, columns: eventColumns,
    search: () => eventsSearch, locale: intlLocale,
    searchable: row => [row.resource_name, row.resource_status, row.resource_status_reason, row.event_time, row.logical_resource_id, row.physical_resource_id].map(value => value ?? '') });
  const clusterTabs = $derived([
    { value: 'detail', label: t('clusters.tabs.detail'), panelId: 'cluster-panel-detail' },
    { value: 'resources', label: cluster?.stack_id ? t('clusters.tabs.resources') : t('clusters.tabs.noResources'), panelId: 'cluster-panel-resources', disabled: !cluster?.stack_id },
    { value: 'events', label: cluster?.stack_id ? t('clusters.tabs.events') : t('clusters.tabs.noEvents'), panelId: 'cluster-panel-events', disabled: !cluster?.stack_id },
  ]);
  type ReadState = { loading: boolean; loaded: boolean; failed: boolean };
  const detail = $state<ReadState>({ loading: true, loaded: false, failed: false });
  const stackResources = $state<ReadState>({ loading: false, loaded: false, failed: false });
  const stackEvents = $state<ReadState>({ loading: false, loaded: false, failed: false });
  let error = $state('');
  const readScope = createDetailReadScope(derived(page, value => value.params.id ?? ''));
  let live = true;
  let lanes: ReturnType<typeof createLanes> | undefined;
  let controller = new AbortController();
  const isInProgress = $derived(cluster?.status?.includes('IN_PROGRESS') ?? false);

  function owns(scope: DetailReadScope) {
    return live && scope.ready && scope.revision === $readScope.revision;
  }

  function createLanes(scope: DetailReadScope, signal: AbortSignal) {
    const lane = <T,>(suffix: string, state: ReadState, apply: (value: T) => void, fail?: (reason: unknown) => void) =>
      createCoalescedRefresh(async (force) => {
        if (!owns(scope) || (suffix && !cluster?.stack_id)) return;
        state.loading = true;
        state.failed = false;
        try {
          const result = await api.get<T>(`/api/v1/clusters/${scope.id}${suffix}`, $auth.token ?? undefined,
            $auth.projectId ?? undefined, { refresh: force, cache: 'no-store', signal });
          if (!owns(scope)) return;
          apply(result);
          state.loaded = true;
        } catch (reason) {
          if (!owns(scope)) return;
          state.failed = true;
          fail?.(reason);
        } finally {
          if (owns(scope)) state.loading = false;
        }
      });
    return {
      detail: lane<Cluster>('', detail, value => { cluster = value; error = ''; }, reason => {
        error = reason instanceof ApiError ? t('clusters.detail.loadFailed', { message: reason.message }) : t('clusters.error.server');
      }),
      resources: lane<StackResource[]>('/stack/resources', stackResources, value => { resources = value; }),
      events: lane<StackEvent[]>('/stack/events', stackEvents, value => { events = value; }),
    };
  }

  $effect(() => {
    if (isInProgress && cluster?.stack_id) untrack(() => { void lanes?.resources.run(); });
  });

  function switchTab(tab: Tab) {
    activeTab = tab;
    if (tab === 'resources' && !stackResources.loaded) void lanes?.resources.run();
    if (tab === 'events' && !stackEvents.loaded) void lanes?.events.run();
  }

  function refreshVisible(force = false) {
    void lanes?.detail.run(force);
    if (cluster?.stack_id && (activeTab === 'resources' || isInProgress)) void lanes?.resources.run(force);
    if (cluster?.stack_id && activeTab === 'events') void lanes?.events.run(force);
  }

  const ar = createAutoRefresh(refreshVisible, {
    storageKey: 'dashboard-cluster-detail',
    defaultActive: true,
    defaultInterval: 10,
    intervalOptions: [10, 15, 30, 60],
    invokeOnMount: false,
  });

  async function handleDelete() {
    const scope = $readScope;
    const target = cluster;
    if (!target || target.id !== scope.id || !owns(scope)) return;
    if (!await confirmDialog(t('clusters.deleteDialog.body', { name: target.name })) || !owns(scope)) return;
    try {
      await api.delete(`/api/v1/clusters/${scope.id}`, $auth.token ?? undefined, $auth.projectId ?? undefined);
      if (owns(scope)) void goto('/dashboard/containers/clusters');
    } catch (e) {
      if (owns(scope)) toast.error(t('clusters.error.deleteFailed', { message: e instanceof ApiError ? e.message : String(e) }));
    }
  }

  function disposeLanes() {
    controller.abort();
    if (lanes) for (const lane of Object.values(lanes)) lane.dispose();
  }

  onDestroy(() => { live = false; disposeLanes(); });
  $effect(() => {
    const scope = $readScope;
    untrack(() => {
      disposeLanes();
      controller = new AbortController();
      lanes = createLanes(scope, controller.signal);
      Object.assign(detail, { loading: true, loaded: false, failed: false });
      Object.assign(stackResources, { loading: false, loaded: false, failed: false });
      Object.assign(stackEvents, { loading: false, loaded: false, failed: false });
      cluster = null;
      error = '';
      resources = [];
      events = [];
      resourcesSearch = '';
      eventsSearch = '';
      resourcesView.reset();
      eventsView.reset();
      activeTab = 'detail';
      void lanes.detail.run();
    });
  });
</script>

<PageShell>
  <div class="flex items-center gap-3 mb-6">
    <a href="/dashboard/containers/clusters" class="text-ink-2 hover:text-ink-0 transition-colors text-sm">{t('clusters.header.backToList')}</a>
  </div>
  {#if cluster}
    <ClusterHeader {cluster} refreshing={detail.loading} {ar} onManualRefresh={() => refreshVisible(true)} onDelete={handleDelete} />
    <ClusterProgressBar {resources} {isInProgress} />
  {/if}

  <Tabs
    id="cluster-detail-tabs"
    value={activeTab}
    items={clusterTabs}
    ariaLabel={t('clusters.tabs.ariaLabel')}
    onchange={(value) => switchTab(value as Tab)}
    class="mb-6"
  />

  <div id={`cluster-panel-${activeTab}`} role="tabpanel" aria-labelledby={`cluster-detail-tabs-${activeTab}`} tabindex="0">
    {#if cluster && error}
      <Alert tone="warning">{error} · {tl('table.lastSuccessfulRead')}</Alert>
    {/if}
    {#if activeTab === 'resources'}
      <ClusterResourcesTab {resources} view={resourcesView} bind:search={resourcesSearch} state={stackResources} onRefresh={() => lanes?.resources.run(true)} />
    {:else if activeTab === 'events'}
      <ClusterEventsTab {events} view={eventsView} bind:search={eventsSearch} state={stackEvents} onRefresh={() => lanes?.events.run(true)} />
    {:else if cluster}
      <ClusterDetailGrid {cluster} />
    {:else}
      <Card>
        {#if detail.loading}
          <LoadingState variant="section" label={tl('state.loadingNamed', { name: t('clusters.list.title') })} />
        {:else if error}
          <Alert tone="danger">{error}</Alert>
          <button class="text-sm text-ink-2" onclick={() => refreshVisible(true)}>{t('clusters.actions.refresh')}</button>
        {/if}
      </Card>
    {/if}
  </div>
</PageShell>
