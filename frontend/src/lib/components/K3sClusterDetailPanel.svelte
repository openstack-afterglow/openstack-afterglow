<script lang="ts">
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import { t } from '$lib/i18n/ns/drover';
  import { onDestroy, untrack } from 'svelte';
  import { auth, authReady, projectSwitching } from '$lib/stores/auth';
  import { derived } from 'svelte/store';
  import { k3sPermissions } from '$lib/stores/k3sPermissions';
  import { goto } from '$app/navigation';
  import { createK3sClusterDetailController, provideK3sClusterDetailController, type ActiveTab } from '$lib/stores/k3sClusterDetailController.svelte';
  import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
  import K3sClusterTabs from '$lib/components/k3s/K3sClusterTabs.svelte';
  import K3sApplications from '$lib/components/dashboard/drover/K3sApplications.svelte';
  import K3sClusterMainPanel from '$lib/components/k3s/K3sClusterMainPanel.svelte';
  import K3sClusterConfigMapsCard from '$lib/components/k3s/K3sClusterConfigMapsCard.svelte';
  import K3sClusterSecretsCard from '$lib/components/k3s/K3sClusterSecretsCard.svelte';
  import K3sClusterServicesCard from '$lib/components/k3s/K3sClusterServicesCard.svelte';
  import K3sClusterDeploymentsCard from '$lib/components/k3s/K3sClusterDeploymentsCard.svelte';
  import K3sClusterPodsCard from '$lib/components/k3s/K3sClusterPodsCard.svelte';
  import K3sNamespaceSelector from '$lib/components/k3s/K3sNamespaceSelector.svelte';
  import K3sStampedeTab from '$lib/components/k3s/K3sStampedeTab.svelte';
  import K3sInstanceViewerOverlay from '$lib/components/k3s/K3sInstanceViewerOverlay.svelte';
  import K3sCloudShellOverlay from '$lib/components/k3s/K3sCloudShellOverlay.svelte';

  interface Props {
    clusterId: string;
    onClose?: () => void;
    adminMode?: boolean;
    adminProjectId?: string;
    initialTab?: ActiveTab;
    onTabChange?: (tab: ActiveTab) => void;
  }

  let { clusterId, onClose, adminMode = false, adminProjectId, initialTab = 'main', onTabChange }: Props = $props();

  const s = createK3sClusterDetailController({
    clusterId: () => clusterId,
    token: () => $auth.token ?? undefined,
    projectId: () => adminMode ? adminProjectId : $auth.projectId ?? undefined,
    transportProjectId: () => $auth.projectId ?? undefined,
    userId: () => $auth.userId,
    adminMode: () => adminMode,
    onClose: () => (onClose ?? (() => goto('/dashboard/drover')))(),
  });
  provideK3sClusterDetailController(s);

  // Administrative resource scope and selected session scope have separate lifetimes.
  // Synchronous invalidation catches selected-project ABA before effects flush.
  let authorityGeneration = $state(0);
  let previousAuthority = '';
  const stopAuthority = derived([auth, authReady, projectSwitching], ([identity, ready, switching]) =>
    JSON.stringify([identity.sessionId, identity.userId, identity.domainId, identity.projectId, ready, switching])
  ).subscribe((authority) => {
    if (authority === previousAuthority) return;
    previousAuthority = authority;
    authorityGeneration += 1;
    s.reset();
  });
  onDestroy(() => { stopAuthority(); s.reset(); });

  // Set initial tab from URL
  $effect.pre(() => {
    s.activeTab = initialTab;
  });

  // Notify parent when tab changes (for URL sync)
  $effect(() => {
    const tab = s.activeTab;
    untrack(() => onTabChange?.(tab));
  });

  createAutoRefresh(() => untrack(async () => {
    if (!$authReady || $projectSwitching) return;
    await Promise.allSettled([s.loadCluster(), s.loadHealth()]);
  }), {
    storageKey: 'k3s-cluster-events',
    invokeOnMount: false,
    defaultActive: true,
    defaultInterval: 15,
    intervalOptions: [10, 15, 30, 60]
  });

  // Primitive scope dependencies avoid resets when the auth store emits a refreshed token.
  const scopeUserId = $derived($auth.userId);
  const scopeProjectId = $derived(adminMode ? adminProjectId : $auth.projectId);

  $effect(() => {
    const userId = scopeUserId;
    const projectId = scopeProjectId;
    const id = clusterId;
    void adminMode;
    void authorityGeneration;
    const ready = $authReady && !$projectSwitching;
    untrack(() => {
      s.reset();
      if (ready && userId && projectId && id) void s.loadCluster();
    });
  });

  $effect(() => {
    const grade = $k3sPermissions.kubeconfigGrade;
    if (!grade || s.isActive) untrack(() => s.checkKubeconfig());
  });

  $effect(() => {
    if (s.cluster?.status === 'ACTIVE' && !s.initialCheckDone) {
      s.initialCheckDone = true;
      untrack(() => {
        s.loadHealth();
        s.loadNamespaces();
      });
    }
  });

  // Lazy-load per tab when first activated
  $effect(() => {
    const tab = s.activeTab;
    if (!s.cluster || s.cluster.status !== 'ACTIVE') return;
    untrack(() => {
      if (tab === 'configmaps' || tab === 'secrets' || tab === 'services' || tab === 'workloads' || tab === 'pods') {
        s.loadNamespaces();
      }
    });
  });
</script>

<div class="relative h-full">
  {#if s.shellOpen}
    <K3sCloudShellOverlay />
  {/if}

  {#if s.viewingInstanceId}
    <K3sInstanceViewerOverlay />
  {/if}

  <div class="flex min-h-full flex-col {onClose && !(s.loading && !s.cluster) ? 'p-6' : ''}">
    <div class="mb-5 flex items-center justify-between">
      <!-- SlidePanel 안에서는 닫기를 SlidePanel 이 그린다(`[data-slide-panel-close]`).
           단독 라우트에서만 목록 백링크를 둔다. -->
      {#if !onClose}
        <a href="/dashboard/drover" class="text-ink-2 hover:text-ink-1 text-sm transition-colors">
          ← Drover
        </a>
      {/if}
    </div>

    {#if s.loading && !s.cluster}
		<LoadingState variant="surface" label={t('clusterDetail.loading')} />
    {:else if s.error}
      <div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm">{s.error}</div>
    {:else if s.cluster}
      <K3sClusterTabs />

      <div
        id={`k3s-panel-${s.activeTab}`}
        role="tabpanel"
        aria-labelledby={`k3s-cluster-tabs-${s.activeTab}`}
        tabindex="0"
      >
      {#if s.activeTab === 'main'}
        <K3sClusterMainPanel>
          {#snippet applications()}
            {#if s.cluster && !adminMode && $authReady && !$projectSwitching && $k3sPermissions.inventory}
              {#key [scopeProjectId, clusterId, authorityGeneration]}
                <K3sApplications cluster={s.cluster} token={$auth.token ?? undefined} projectId={$auth.projectId ?? undefined} editable={$k3sPermissions.editClusters} />
              {/key}
            {/if}
          {/snippet}
        </K3sClusterMainPanel>
      {:else if s.activeTab === 'configmaps' && $k3sPermissions.workloads}
        <K3sNamespaceSelector />
        <K3sClusterConfigMapsCard />
      {:else if s.activeTab === 'secrets' && $k3sPermissions.workloads}
        <K3sNamespaceSelector />
        <K3sClusterSecretsCard />
      {:else if s.activeTab === 'services'}
        <K3sNamespaceSelector />
        <K3sClusterServicesCard />
      {:else if s.activeTab === 'workloads'}
        <K3sNamespaceSelector />
        <K3sClusterDeploymentsCard />
      {:else if s.activeTab === 'pods'}
        <K3sNamespaceSelector />
        <K3sClusterPodsCard />
      {:else if s.activeTab === 'stampede'}
        <K3sStampedeTab />
      {/if}
      </div>
    {/if}
  </div>
</div>
