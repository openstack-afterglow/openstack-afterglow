<script lang="ts">
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import PageShell from '$lib/components/ui/PageShell.svelte';
  import { confirmDialog } from '$lib/stores/confirm.svelte';
  import { onDestroy, untrack } from 'svelte';
  import { auth } from '$lib/stores/auth';
  import { sessionScopeKey } from '$lib/utils/authSession';
  import { api, ApiError } from '$lib/api/client';
  import type { LoadBalancer } from '$lib/types/loadbalancer';
  import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
  import SlidePanel from '$lib/components/SlidePanel.svelte';
  import LoadBalancerDetailPanel from '$lib/components/LoadBalancerDetailPanel.svelte';
  import StatusChip from '$lib/components/ui/StatusChip.svelte';
  import PageHeader from '$lib/components/ui/PageHeader.svelte';
  import BulkSelectionOverlay from '$lib/components/ui/BulkSelectionOverlay.svelte';
  import SelectionCheckbox from '$lib/components/ui/SelectionCheckbox.svelte';
  import SelectionToolbar from '$lib/components/ui/SelectionToolbar.svelte';
  import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
  import { createTargetedRefresh } from '$lib/utils/targetedRefresh.svelte';
  import { isPendingLoadBalancer, mergeLoadBalancerStatus } from '$lib/utils/loadBalancerStatus';
  import { createResourceSelection } from '$lib/utils/resourceSelection.svelte';
  import { executeBulkMutations } from '$lib/utils/bulkActions';
  import { toast } from '$lib/stores/toast';
  import { isDroverLoadBalancer } from '$lib/utils/droverLoadBalancer';
  import { t } from '$lib/i18n/ns/network-pages';
  import { CompactResourceCard, Button } from '$lib/components/ui';
  import { beginExperienceAction, beginExperienceLoad, experienceApplied, experienceDiscarded, experienceState, type ExperienceContext } from '$lib/utils/experience';
  import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
  import RegexSearch from '$lib/components/ui/RegexSearch.svelte';
  import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
  import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
  import { t as tr } from '$lib/i18n/ns/network-resources';
  import { t as tc } from '$lib/i18n/ns/common';


  let selectedLbId = $state<string | null>(null);

  function openLbPanel(id: string) {
    selectedLbId = id;
    history.pushState({ lbId: id }, '', `/dashboard/network/loadbalancers/${id}`);
  }
  function closeLbPanel() {
    selectedLbId = null;
    history.pushState({}, '', '/dashboard/network/loadbalancers');
  }

  let loadbalancers = $state<LoadBalancer[]>([]);
  let loading = $state(true);
  let error = $state('');
  let selection = createResourceSelection();
  let busy = $state(false);
  let stateVersion = $state(0);
  let loadedOwner = $state('');
  let listReading = $state(false);
  let live = true;
  onDestroy(() => { live = false; });
  let search = $state('');
  const columns = (): TableColumn<LoadBalancer>[] => [
    { key: 'name', label: tr('network.labels.name'), value: row => row.name || row.id },
    { key: 'status', label: t('networksTable.status'), value: row => row.status },
    { key: 'vip', label: 'VIP', value: row => row.vip_address },
    { key: 'operating', label: t('topologyLoadBalancer.operatingStatus'), value: row => row.operating_status },
  ];
  const view = createTableView({ rows: () => loadbalancers, columns, search: () => search, searchable: row => [row.name, row.id, row.status, row.vip_address ?? '', row.operating_status ?? ''] });
  const visibleSelectableIds = $derived(new Set(view.rows.filter(row => selectableIds.has(row.id)).map(row => row.id)));
  $effect(() => { const ids = visibleSelectableIds; untrack(() => selection.retain(ids)); });
  let selectableIds = $derived(new Set(loadbalancers.filter((lb) => !isDroverLoadBalancer(lb)).map((lb) => lb.id)));
  const selectedCount = $derived([...visibleSelectableIds].filter((id) => selection.ids.has(id)).length);
  const allSelected = $derived(visibleSelectableIds.size > 0 && selectedCount === visibleSelectableIds.size);
  const indeterminate = $derived(selectedCount > 0 && !allSelected);

  async function bulkDelete() {
    const ids = [...selection.ids].filter((id) => selectableIds.has(id));
    if (ids.length === 0) return;
    if (!await confirmDialog(t('loadBalancers.bulk.confirmDelete', { count: ids.length }))) return;
    const tokenSnapshot = $auth.token ?? undefined;
    const projectSnapshot = $auth.projectId ?? undefined;
    busy = true;
    const experience = beginExperienceAction('network', 'delete', 'resource.list');
    try {
      const results = await executeBulkMutations(ids, (id) => api.withExperience(experience).delete(`/api/v1/loadbalancers/${id}`, tokenSnapshot, projectSnapshot));
      const succeeded = results.filter((result) => result.ok).map((result) => result.id);
      if (projectSnapshot === ($auth.projectId ?? undefined)) selection.remove(succeeded);
      if (succeeded.length > 0) toast.success(t('loadBalancers.toast.deleteRequested', { count: succeeded.length }));
      const failedCount = results.length - succeeded.length;
      if (failedCount > 0) {
        toast.error(t('loadBalancers.toast.deleteFailed', { count: failedCount }));
        experienceState(experience, 'error');
        if (experience) void experienceApplied(experience);
      }
      if (projectSnapshot === ($auth.projectId ?? undefined)) await fetchLoadbalancers({ refresh: true }, experience);
    } finally {
      busy = false;
    }
  }

  async function fetchLoadbalancers(opts?: { refresh?: boolean }, experience: ExperienceContext | undefined = beginExperienceLoad('network', 'resource.list')) {
    const owner = viewOwner;
    const version = ++stateVersion;
    const current = () => live && version === stateVersion && viewOwner === owner;
    listReading = true;
    if (loading) experienceState(experience, 'loading');
    try {
      const rows = await api.withExperience(experience).get<LoadBalancer[]>('/api/v1/loadbalancers', $auth.token ?? undefined, $auth.projectId ?? undefined, opts);
      if (!current()) { experienceDiscarded(experience, 'stale'); return; }
      loadbalancers = rows;
      loadedOwner = owner;
      if (selection.count > 0) {
        selection.retain(loadbalancers.filter((lb) => !isDroverLoadBalancer(lb)).map((lb) => lb.id));
      }
      error = '';
      experienceState(experience, loadbalancers.length ? 'ready' : 'empty');
      if (experience) void experienceApplied(experience, {}, current);
    } catch (e) {
      if (!current()) { experienceDiscarded(experience, 'stale'); return; }
      error = e instanceof ApiError ? t('loadBalancers.error.fetchFailed', { status: e.status }) : t('loadBalancers.error.server');
      experienceState(experience, 'error');
      if (experience) void experienceApplied(experience, {}, current);
    } finally {
      if (current()) { loading = false; listReading = false; }
    }
  }

  const ar = createAutoRefresh(() => fetchLoadbalancers(), {
    storageKey: 'dashboard-network-lb',
    defaultActive: true,
    defaultInterval: 30,
    intervalOptions: [10, 15, 30, 60],
    invokeOnMount: false,
  });

  const viewOwner = $derived(`${sessionScopeKey($auth)}:${Boolean($auth.token)}`);
  createTargetedRefresh<LoadBalancer>({
    enabled: () => ar.active && !!$auth.token && !!$auth.projectId && !listReading && loadedOwner === viewOwner,
    scope: () => `${viewOwner}:${stateVersion}`,
    targets: () => loadbalancers.filter((lb) => isPendingLoadBalancer(lb.status)).map((lb) => lb.id),
    read: (id, signal) => api.get(`/api/v1/loadbalancers/${encodeURIComponent(id)}`, $auth.token ?? undefined, $auth.projectId ?? undefined, { cache: 'no-store', signal }),
    apply: (id, observed) => {
      const index = loadbalancers.findIndex((lb) => lb.id === id);
      if (index !== -1) loadbalancers[index] = mergeLoadBalancerStatus(loadbalancers[index], observed);
    },
  });
  $effect(() => {
    viewOwner;
    const authorized = untrack(() => !!$auth.projectId && !!$auth.token);
    untrack(() => {
      loadbalancers = [];
      selectedLbId = null;
      selection.clear();
      search = ''; view.reset();
      if (authorized) void fetchLoadbalancers();
    });
  });
</script>

<PageShell class="bulk-selection-page">
  <PageHeader breadcrumb={t('loadBalancers.breadcrumb')} title={t('loadBalancers.title')}>
    {#snippet actions()}
      <AutoRefreshControl
        bind:active={ar.active}
        bind:intervalSeconds={ar.intervalSeconds}
        intervalOptions={ar.intervalOptions}
        refreshing={loading}
        onManualRefresh={() => fetchLoadbalancers({ refresh: true }, beginExperienceAction('network', 'refresh', 'resource.list'))}
      />
      <TutorialStartButton tour="load-balancers" compactOnMobile />
      <a href="/dashboard/network/loadbalancers/new" data-tour="load-balancers-create-open" class="bg-surface-selected hover:bg-surface-selected text-ink-0 text-sm font-medium px-4 py-2 rounded-lg transition-colors">{t('loadBalancers.actions.create')}</a>
    {/snippet}
  </PageHeader>

  <RegexSearch id="load-balancer-search" bind:value={search} />
  <TableViewControls {view} class="" />
  {#if loadbalancers.length > 0 && view.rows.length === 0}<p class="text-sm text-ink-2">{tc('table.noMatches')}</p>{/if}
  {#if error}<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm mb-4">{error}</div>{/if}

  <div data-tour="load-balancers-list-section">
  {#if loading}
    <LoadingState variant="surface" label={t('loadBalancers.loading')} />
  {:else if loadbalancers.length === 0}
    <div class="text-center py-20 text-ink-2">
      <div class="text-5xl mb-4">⚖️</div>
      <p class="text-lg">{t('loadBalancers.empty.title')}</p>
      <a href="/dashboard/network/loadbalancers/new" class="text-warm-text hover:text-warm-text-hover text-sm mt-2 inline-block">{t('loadBalancers.empty.create')}</a>
    </div>
  {:else}
    <div class="motion-stagger flex flex-col gap-3.5">
    <div class="flex justify-end mb-3">
      <SelectionToolbar
        label={t('loadBalancers.title')}
        ariaLabel={t('loadBalancers.selection.selectAll')}
        checked={allSelected}
        indeterminate={indeterminate}
        selectedCount={selectedCount}
        disabled={busy || visibleSelectableIds.size === 0}
        onToggle={() => selection.toggleAll(visibleSelectableIds)}
      />
    </div>
      {#each view.rows as lb (lb.id)}
        {@const isProtected = isDroverLoadBalancer(lb)}
        <CompactResourceCard selected={selection.has(lb.id)}>
          <div class="flex items-center gap-2">
            <SelectionCheckbox checked={selection.has(lb.id)} disabled={busy || isProtected} unavailable={isProtected} title={isProtected ? t('loadBalancers.selection.protected') : undefined} ariaLabel={t('loadBalancers.selection.select', { name: lb.name || lb.id.slice(0, 12) })} onclick={() => selection.toggle(lb.id)} />
            <strong class="min-w-0 flex-1 break-all">{lb.name || lb.id.slice(0, 12)}</strong><StatusChip status={lb.status} />
          </div>
          <p class="font-mono text-xs text-ink-2">VIP {lb.vip_address ?? '—'}{#if lb.operating_status} · {lb.operating_status}{/if}</p>
          {#snippet actions()}<Button variant="secondary" size="sm" onclick={() => openLbPanel(lb.id)}>{t('loadBalancers.actions.detail')}</Button>{/snippet}
        </CompactResourceCard>
      {/each}
    </div>
  {/if}
  </div>
</PageShell>
<BulkSelectionOverlay
  count={selectedCount}
  ariaLabel={t('loadBalancers.bulk.ariaLabel')}
  actions={[{ key: 'delete', label: t('loadBalancers.actions.delete'), tone: 'danger', onAction: bulkDelete }]}
  {busy}
  onClear={() => selection.clear()}
/>

{#if selectedLbId}
  <SlidePanel onClose={closeLbPanel} ariaLabel={t('loadBalancers.detail.ariaLabel')}>
    <LoadBalancerDetailPanel
      lbId={selectedLbId}
      onClose={closeLbPanel}
      onDeleted={() => { fetchLoadbalancers(); closeLbPanel(); }}
    />
  </SlidePanel>
{/if}
