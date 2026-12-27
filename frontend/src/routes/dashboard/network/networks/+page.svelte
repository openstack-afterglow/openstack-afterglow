<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import { t as tl } from '$lib/i18n/ns/common';
  import { t } from '$lib/i18n/ns/network-pages';
  import { confirmDialog } from '$lib/stores/confirm.svelte';
  import { onDestroy, untrack } from 'svelte';
  import { auth } from '$lib/stores/auth';
  import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
  import { sessionScopeKey } from '$lib/utils/authSession';
  import { api, ApiError } from '$lib/api/client';
  import { createSwr } from '$lib/utils/swr.svelte';
  import { apiMut } from '$lib/api/mutations';
  import type { Network, FloatingIp } from '$lib/types/networks';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
  import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
  import SlidePanel from '$lib/components/SlidePanel.svelte';
  import NetworkDetailPanel from '$lib/components/NetworkDetailPanel.svelte';
  import BulkSelectionOverlay, { type BulkSelectionAction } from '$lib/components/ui/BulkSelectionOverlay.svelte';
  import FloatingIpAllocateModal from '$lib/components/network/FloatingIpAllocateModal.svelte';
  import NetworkCreateModal from '$lib/components/dashboard/network/networks/NetworkCreateModal.svelte';
  import NetworksTableCard from '$lib/components/dashboard/network/networks/NetworksTableCard.svelte';
  import FloatingIpCard from '$lib/components/dashboard/network/networks/FloatingIpCard.svelte';
  import { toast } from '$lib/stores/toast';
  import { createResourceSelection } from '$lib/utils/resourceSelection.svelte';
  import { executeBulkMutations, partitionBulkIds } from '$lib/utils/bulkActions';
  import { Alert, Button, EmptyState, Field, Pagination, PageHeader, PageShell, ResourceToolbar, SelectInput } from '$lib/components/ui';
  import { beginExperienceAction, beginExperienceLoad, experienceApplied, experienceState, type ExperienceContext } from '$lib/utils/experience';
  import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';

  let networks = $state<Network[]>([]);
  let floatingIps = $state<FloatingIp[]>([]);
  let loading = $state(true);
  let networksBusy = $state(false);
  let floatingBusy = $state(false);
  let defaultBusy = $state(false);
  let floatingLoading = $state(true);
  let floatingError = $state('');
  let ownerGeneration = 0;
  let networkRequest = 0;
  let floatingRequest = 0;
  let defaultRequest = 0;
  let error = $state('');
  let hasInventory = $state(false);
  let deleting = $state<string | null>(null);
  let selectedNetworkId = $state<string | null>(null);
  let defaultNetworkId = $state<string | null>(null);
  let settingDefault = $state<string | null>(null);
  let showAllocateModal = $state(false);
  let showModal = $state(false);
  let creating = $state(false);
  let createError = $state('');
  let lastCreated = $state<string | null>(null);
  let activeDomain = $state<'networks' | 'floating-ips' | null>(null);
  let selection = createResourceSelection();
  let busy = $state(false);
  let search = $state('');
  const columns = (): TableColumn<Network>[] => [
    { key: 'name', label: tl('table.name'), value: row => row.name || row.id },
    { key: 'cidr', label: 'CIDR', value: row => row.cidrs?.join(', ') || null, filterValues: row => row.cidrs?.length ? row.cidrs : [null] },
    { key: 'type', label: t('networksTable.type'), value: row => row.is_external ? 'external' : row.is_shared ? 'shared' : 'internal', format: (_value, row) => row.is_external ? t('networksTable.external') : row.is_shared ? t('networksTable.shared') : t('networksTable.internal') },
    { key: 'subnets', label: t('networksTable.subnets'), value: row => row.subnets.length },
    { key: 'status', label: t('networksTable.status'), value: row => row.status },
  ];
  const view = createTableView({ rows: () => networks, columns, search: () => search, searchable: row => [row.name, row.id, ...(row.cidrs ?? [])] });
  let floatingSearch = $state('');
  const floatingColumns = (): TableColumn<FloatingIp>[] => [
    { key: 'address', label: t('floatingIpCard.title'), value: row => row.floating_ip_address },
    { key: 'fixed', label: t('floatingIps.columns.fixedIp'), value: row => row.fixed_ip_address },
    { key: 'status', label: t('floatingIps.columns.status'), value: row => row.status },
  ];
  const floatingView = createTableView({ rows: () => floatingIps, columns: floatingColumns, search: () => floatingSearch, searchable: row => [row.id, row.floating_ip_address, row.fixed_ip_address ?? '', row.status] });
  const visibleFloatingIds = $derived(new Set(floatingView.rows.map(row => row.id)));
  $effect(() => { const ids = visibleFloatingIds; untrack(() => { if (activeDomain === 'floating-ips') selection.retain(ids); }); });
  let displayPage = $state(1);
  let pageSize = $state(20);
  let stateVersion = 0;
  let live = true;
  onDestroy(() => { live = false; });
  const filteredNetworks = $derived(view.rows);
  const pageCount = $derived(Math.max(1, Math.ceil(filteredNetworks.length / pageSize)));
  const visibleNetworks = $derived(filteredNetworks.slice((Math.min(displayPage, pageCount) - 1) * pageSize, Math.min(displayPage, pageCount) * pageSize));
  $effect(() => { search; view.sort; view.filters; pageSize; displayPage = 1; });
  $effect(() => { if (displayPage > pageCount) displayPage = pageCount; });
  let selectableNetworkIds = $derived(new Set(networks.filter((network) => network.project_id === $auth.projectId && !network.is_external).map((network) => network.id)));
  const visibleSelectableIds = $derived(new Set(visibleNetworks.filter((network) => selectableNetworkIds.has(network.id)).map((network) => network.id)));
  $effect(() => { search; view.sort; view.filters; displayPage; pageSize; untrack(() => { if (activeDomain === 'networks') selection.clear(); }); });
  $effect(() => { const ids = visibleSelectableIds; untrack(() => { if (activeDomain === 'networks') selection.retain(ids); }); });
  let selectableFloatingIpIds = $derived(new Set(floatingIps.map((fip) => fip.id)));

  function toggleSelect(domain: 'networks' | 'floating-ips', id: string) {
    if (activeDomain !== domain) {
      selection.clear();
      activeDomain = domain;
    }
    selection.toggle(id);
  }
  function toggleAll(domain: 'networks' | 'floating-ips') {
    if (activeDomain !== domain) {
      selection.clear();
      activeDomain = domain;
    }
    selection.toggleAll(domain === 'networks' ? visibleSelectableIds : visibleFloatingIds);
  }

  $effect(() => { if (!showModal) createError = ''; });

  const tok = () => $auth.token ?? undefined;
  const pid = () => $auth.projectId ?? undefined;
  const { swrGet, swrSet } = createSwr(() => sessionScopeKey($auth));

  async function fetchNetworks(opts?: { refresh?: boolean }, experience: ExperienceContext | undefined = beginExperienceLoad('network', 'resource.list')) {
    const path = '/api/v1/networks';
    const projectId = pid();
    const owner = viewOwner;
    const generation = ownerGeneration;
    const request = ++networkRequest;
    const owns = () => live && viewOwner === owner && ownerGeneration === generation && networkRequest === request;
    networksBusy = true;
    let appliedVersion = 0;
    const current = () => owns() && appliedVersion === stateVersion;
    if (loading || opts?.refresh) experienceState(experience, 'loading');
    const cached = swrGet<Network[]>(path);
    if (cached && networks.length === 0) {
      networks = cached;
      hasInventory = true;
      loading = false;
      const cachedVersion = ++stateVersion;
      experienceState(experience, cached.length ? 'ready' : 'empty');
      if (experience) void experienceApplied(experience, { transport: 'cache' }, () => owns() && stateVersion === cachedVersion);
    }
    try {
      const result = await api.withExperience(experience).get<Network[]>(path, tok(), projectId, opts);
      if (!owns()) return;
      networks = result;
      hasInventory = true;
      swrSet(path, networks);
      if (activeDomain === 'networks') selection.retain(visibleSelectableIds);
      error = '';
      appliedVersion = ++stateVersion;
      if (experience?.action !== 'create') experienceState(experience, networks.length ? 'ready' : 'empty');
      if (experience) void experienceApplied(experience, {}, current);
    } catch (e) {
      if (!owns()) return;
      error = e instanceof ApiError ? t('networks.loadFailed', { status: e.status }) : t('networks.serverError');
      appliedVersion = ++stateVersion;
      experienceState(experience, 'error');
      if (experience) void experienceApplied(experience, {}, current);
    } finally { if (owns()) { loading = false; networksBusy = false; } }
  }

  async function fetchDefaultNetwork(opts?: { refresh?: boolean }) {
    const owner = viewOwner;
    const generation = ownerGeneration;
    const request = ++defaultRequest;
    const owns = () => live && viewOwner === owner && ownerGeneration === generation && defaultRequest === request;
    defaultBusy = true;
    try {
      const record = await api.get<{ network_id: string | null }>('/api/v1/networks/default', tok(), pid(), opts);
      if (owns()) defaultNetworkId = record.network_id;
    } catch { /* Preserve the last known default on a transient failure. */ }
    finally { if (owns()) defaultBusy = false; }
  }

  async function setAsDefault(networkId: string) {
    if (!selectableNetworkIds.has(networkId)) {
      toast.warning(t('networks.onlyOwnedDefault'));
      return;
    }
    const owner = viewOwner;
    const generation = ownerGeneration;
    const owns = () => live && viewOwner === owner && ownerGeneration === generation;
    defaultRequest++;
    defaultBusy = false;
    settingDefault = networkId;
    const experience = beginExperienceAction('network', 'update', 'resource.list');
    try {
      await api.withExperience(experience).put('/api/v1/networks/default', { network_id: networkId }, tok(), pid());
      if (!owns()) return;
      defaultNetworkId = networkId;
      if (experience) void experienceApplied(experience);
    } catch (e) {
      if (!owns()) return;
      toast.error(t('networks.setDefaultFailed', { error: e instanceof ApiError ? e.message : String(e) }));
      experienceState(experience, 'error');
      if (experience) void experienceApplied(experience);
    } finally { if (owns()) settingDefault = null; }
  }

  async function fetchFloatingIps(opts?: { refresh?: boolean }, experience: ExperienceContext | undefined = beginExperienceLoad('network', 'resource.list')) {
    const owner = viewOwner;
    const generation = ownerGeneration;
    const request = ++floatingRequest;
    const owns = () => live && viewOwner === owner && ownerGeneration === generation && floatingRequest === request;
    floatingBusy = true;
    try {
      const result = await api.withExperience(experience).get<FloatingIp[]>('/api/v1/networks/floating-ips', tok(), pid(), opts);
      if (!owns()) return;
      floatingIps = result;
      floatingError = '';
      if (activeDomain === 'floating-ips') selection.retain(floatingIps.map((fip) => fip.id));
      experienceState(experience, floatingIps.length ? 'ready' : 'empty');
      if (experience) void experienceApplied(experience, {}, owns);
    } catch (e) {
      if (!owns()) return;
      floatingError = e instanceof ApiError ? e.message : t('floatingIps.error.loadFailed');
      experienceState(experience, 'error');
      if (experience) void experienceApplied(experience, {}, owns);
    } finally {
      if (owns()) { floatingLoading = false; floatingBusy = false; }
    }
  }
  async function runBulkAction(domain: 'networks' | 'floating-ips', eligible: ReadonlySet<string>, mutate: (id: string, token: string | undefined, projectId: string | undefined, experience: ExperienceContext | undefined) => Promise<unknown>) {
    const snapshotIds = [...selection.ids];
    const { eligible: eligibleIds, skipped } = partitionBulkIds(snapshotIds, eligible);
    if (eligibleIds.length === 0) return;
    if (!await confirmDialog(t(domain === 'networks' ? 'networks.bulk.deleteConfirm' : 'networks.bulk.releaseConfirm', { count: eligibleIds.length, skipped: skipped.length }))) return;
    const tokenSnapshot = tok();
    const projectSnapshot = pid();
    busy = true;
    const experience = beginExperienceAction('network', 'delete', 'resource.list');
    try {
      const results = await executeBulkMutations(eligibleIds, (id) => mutate(id, tokenSnapshot, projectSnapshot, experience));
      const succeeded = results.filter((result) => result.ok).map((result) => result.id);
      const failedCount = results.length - succeeded.length;
      const sameProjectDomain = projectSnapshot === pid() && activeDomain === domain;
      if (sameProjectDomain) selection.remove(succeeded);
      if (succeeded.length > 0) toast.success(t(domain === 'networks' ? 'networks.bulk.deleteDone' : 'networks.bulk.releaseDone', { count: succeeded.length }));
      if (failedCount > 0) {
        toast.error(t(domain === 'networks' ? 'networks.bulk.deleteFailed' : 'networks.bulk.releaseFailed', { count: failedCount }));
        experienceState(experience, 'error');
        if (experience) void experienceApplied(experience);
      }
      if (skipped.length > 0) toast.warning(t(domain === 'networks' ? 'networks.bulk.deleteSkipped' : 'networks.bulk.releaseSkipped', { count: skipped.length }));
      if (sameProjectDomain) {
        if (domain === 'networks') await fetchNetworks({ refresh: true }, experience);
        else await fetchFloatingIps(undefined, experience);
      }
    } finally {
      busy = false;
    }
  }
  function bulkActions(): BulkSelectionAction[] {
    if (activeDomain === 'networks') {
      return [{
        key: 'delete-network',
        label: t('networks.delete'),
        tone: 'danger',
        disabled: partitionBulkIds(selection.ids, selectableNetworkIds).eligible.length === 0,
        onAction: () => runBulkAction('networks', selectableNetworkIds, (id, token, projectId, experience) => api.withExperience(experience).delete(`/api/v1/networks/${id}`, token, projectId)),
      }];
    }
    if (activeDomain === 'floating-ips') {
      return [{
        key: 'release-floating-ip',
        label: t('networks.release'),
        tone: 'warning',
        disabled: partitionBulkIds(selection.ids, selectableFloatingIpIds).eligible.length === 0,
        onAction: () => runBulkAction('floating-ips', selectableFloatingIpIds, (id, token, projectId, experience) => api.withExperience(experience).delete(`/api/v1/networks/floating-ips/${id}`, token, projectId)),
      }];
    }
    return [];
  }

  function forceRefresh() {
    if (!pid()) return;
    const opts = { refresh: true };
    void fetchNetworks(opts, beginExperienceAction('network', 'refresh', 'resource.list'));
    void fetchFloatingIps(opts);
    if (!settingDefault) void fetchDefaultNetwork(opts);
  }

  async function createNetwork(body: Record<string, unknown>): Promise<boolean> {
    creating = true; createError = '';
    const experience = beginExperienceAction('network', 'create', 'resource.list');
    try {
      const created = await apiMut(t('networks.create'), () => api.withExperience(experience).post<Network>('/api/v1/networks', body, tok(), pid()));
      lastCreated = created.id;
      await fetchNetworks(undefined, experience);
      // Show the page holding the new network so its row (and the tutorial anchor) is visible.
      const index = filteredNetworks.findIndex((network) => network.id === created.id);
      if (index >= 0) displayPage = Math.floor(index / pageSize) + 1;
      return true;
    } catch (e) {
      createError = e instanceof ApiError ? e.message : t('networks.createFailed');
      experienceState(experience, 'error');
      if (experience) void experienceApplied(experience);
      return false;
    } finally { creating = false; }
  }

  async function deleteNetwork(id: string, name: string, isExternal: boolean) {
    if (!selectableNetworkIds.has(id)) { toast.warning(t('networks.onlyOwnedDelete')); return; }
    if (isExternal) { toast.warning(t('networks.externalDelete')); return; }
    if (!await confirmDialog(`${t('networks.deleteConfirm', { name: name ? `${name} (${id})` : id })}\n${t('list.deleteImpact')}`)) return;
    deleting = id;
    const experience = beginExperienceAction('network', 'delete', 'resource.list');
    try {
      await apiMut(t('networks.deleteAction'), () => api.withExperience(experience).delete(`/api/v1/networks/${id}`, tok(), pid()));
      await fetchNetworks(undefined, experience);
    } catch {
      experienceState(experience, 'error');
      if (experience) void experienceApplied(experience);
    }
    finally { deleting = null; }
  }

  function openNetworkPanel(id: string) {
    selectedNetworkId = id;
    history.pushState({ networkId: id }, '', `/dashboard/network/networks/${id}`);
  }
  function closeNetworkPanel() {
    selectedNetworkId = null;
    history.pushState({}, '', '/dashboard/network/networks');
  }

  const ar = createAutoRefresh(() => {
    if (!pid()) return;
    if (!networksBusy) void fetchNetworks();
    if (!floatingBusy) void fetchFloatingIps();
    if (!defaultBusy && !settingDefault) void fetchDefaultNetwork();
  }, {
    storageKey: 'dashboard-network-networks',
    defaultActive: true, defaultInterval: 30, intervalOptions: [10, 15, 30, 60], invokeOnMount: false,
  });

  const viewOwner = $derived(sessionScopeKey($auth));
  $effect(() => {
    viewOwner;
    const projectId = untrack(() => $auth.projectId);
    untrack(() => {
      selection.clear();
      activeDomain = null;
      ownerGeneration++;
      networks = [];
      floatingIps = [];
      defaultNetworkId = settingDefault = null;
      error = floatingError = '';
      networksBusy = floatingBusy = defaultBusy = false;
      loading = floatingLoading = !!projectId;
      hasInventory = false;
      displayPage = 1;
      search = '';
      view.reset();
      floatingSearch = '';
      floatingView.reset();
      if (!projectId) return;
      void fetchNetworks();
      void fetchFloatingIps();
      void fetchDefaultNetwork();
    });
  });
</script>

{#snippet listPlaceholder()}
	{#if loading}
	    <LoadingState variant="table" columns={6} label={tl('state.loadingNamed', { name: t('networks.title') })} />
	{:else if error}
	<Alert tone="danger">{error}</Alert>
	{:else if networks.length === 0}
	    <EmptyState headline={t('networks.empty')} description={t('networks.emptyDescription')} />
	{:else if networks.length > 0}
	<EmptyState headline={t('list.noMatches')} />
	{/if}
{/snippet}

<NetworkCreateModal bind:open={showModal} {creating} error={createError} onCreate={createNetwork} />

<PageShell class="bulk-selection-page space-y-4">
  <PageHeader breadcrumb={t('networks.breadcrumb')} title={hasInventory ? `${t('networks.title')} (${networks.length})` : t('networks.title')}>
    {#snippet meta()}
      <p aria-live="polite">{$auth.domainName ? `${$auth.domainName} / ` : ''}{$auth.projectName || $auth.projectId || '—'} · {#if hasInventory}{t('list.results', { shown: filteredNetworks.length, total: networks.length })}{:else if loading}<LoadingState variant="inline" label={t('list.loading')} />{:else}{t('list.unavailable')}{/if}</p>
    {/snippet}
    {#snippet actions()}
      <TutorialStartButton tour="networks" compactOnMobile />
      <Button onclick={() => showModal = true} variant="primary" dataTour="networks-create-open">{t('networks.createButton')}</Button>
    {/snippet}
  </PageHeader>
  <ResourceToolbar label={t('networks.toolbar')}>
    <TableControls {view} id="user-network-search" bind:search label={t('list.search')} placeholder={t('list.searchPlaceholder')} class={networks.length && !loading ? 'lg:hidden' : ''} />
    <Button variant="ghost" onclick={() => { search = ''; view.reset(); }}>{t('list.reset')}</Button>
    {#snippet actions()}
      <AutoRefreshControl
        bind:active={ar.active}
        bind:intervalSeconds={ar.intervalSeconds}
        intervalOptions={ar.intervalOptions}
        refreshing={networksBusy && floatingBusy}
        onManualRefresh={forceRefresh}
      />
    {/snippet}
  </ResourceToolbar>

  {#if error && !loading && visibleNetworks.length > 0}<Alert tone="danger">{error}</Alert>{/if}

  <div data-tour="networks-list">
    <div class="flex flex-col gap-4">
      <NetworksTableCard
        {view}
        placeholder={listPlaceholder}
        networks={loading ? [] : visibleNetworks} {defaultNetworkId} {deleting} {settingDefault}
        selectedIds={selection.ids}
        selectableIds={visibleSelectableIds}
        selectionDisabled={loading || busy}
        onToggleSelect={(id) => toggleSelect('networks', id)}
        onToggleAll={() => toggleAll('networks')}
        onOpenPanel={openNetworkPanel} onSetDefault={setAsDefault} onDelete={deleteNetwork}
        highlightId={lastCreated}
      />
      {#if !loading && networks.length > 0}
      <div class="flex flex-wrap items-end justify-between gap-3">
        <Field label={t('list.pageSize')} for="user-networks-page-size"><SelectInput id="user-networks-page-size" bind:value={() => String(pageSize), (value) => pageSize = Number(value)}>{#each [20, 50, 100] as size}<option value={size}>{size}</option>{/each}</SelectInput></Field>
        <Pagination class="!mt-0" page={displayPage} totalPages={pageCount} hasPrev={displayPage > 1} hasNext={displayPage < pageCount} onPrev={() => displayPage--} onNext={() => displayPage++} />
      </div>
      {/if}
    </div>
  </div>
  <section class="space-y-3">
    <TableControls view={floatingView} id="network-floating-search" label={t('floatingIpCard.title')} bind:search={floatingSearch} />
      <FloatingIpCard
        loading={floatingLoading} busy={floatingBusy} error={floatingError}
        emptyLabel={floatingIps.length ? tl('table.noMatches') : undefined}
        floatingIps={floatingView.rows}
        hasExternalNetwork={networks.some((n) => n.is_external)}
        selectedIds={selection.ids}
        selectableIds={visibleFloatingIds}
        selectionDisabled={busy}
        onToggleSelect={(id) => toggleSelect('floating-ips', id)}
        onToggleAll={() => toggleAll('floating-ips')}
        onAllocateClick={() => (showAllocateModal = true)}
      />
  </section>
</PageShell>

<BulkSelectionOverlay
  count={selection.count}
  ariaLabel={t('networks.bulkAria')}
  actions={bulkActions()}
  {busy}
  onClear={() => { selection.clear(); activeDomain = null; }}
/>

<FloatingIpAllocateModal
  bind:open={showAllocateModal} {networks}
  token={tok()} projectId={pid()} onAllocated={() => fetchFloatingIps()}
/>

{#if selectedNetworkId}
  <SlidePanel onClose={closeNetworkPanel} ariaLabel={t('networks.detail')} width="w-full md:w-[60vw] max-w-2xl">
    <NetworkDetailPanel
      networkId={selectedNetworkId} apiBase="/api/v1/networks"
      onClose={closeNetworkPanel} token={tok()} projectId={pid()}
    />
  </SlidePanel>
{/if}
