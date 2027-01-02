<script lang="ts">
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import { t } from '$lib/i18n/ns/network-resources';
  import { auth } from '$lib/stores/auth';
  import { untrack } from 'svelte';
  import { sessionScopeKey } from '$lib/utils/authSession';
  import { adminInventoryScope } from '$lib/stores/adminInventoryScope';
  import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
  import {
    createLoadbalancerDetailController,
    provideLoadbalancerDetailController,
  } from '$lib/stores/loadbalancerDetailController.svelte';
  import LoadBalancerDetailHeader from '$lib/components/loadbalancer/LoadBalancerDetailHeader.svelte';
  import LoadBalancerErrorTree from '$lib/components/loadbalancer/LoadBalancerErrorTree.svelte';
  import LoadBalancerListenersSection from '$lib/components/loadbalancer/LoadBalancerListenersSection.svelte';
  import LoadBalancerPoolsSection from '$lib/components/loadbalancer/LoadBalancerPoolsSection.svelte';

  interface Props {
    lbId: string;
    isAdmin?: boolean;
    onClose?: () => void;
    onDeleted?: () => void;
  }

  let { lbId, isAdmin = false, onClose, onDeleted }: Props = $props();

  const owner = $derived(`${sessionScopeKey($auth)}:${Boolean($auth.token)}:${isAdmin ? $adminInventoryScope.revision : ''}`);
  const s = createLoadbalancerDetailController({
    lbId: () => lbId,
    token: () => $auth.token ?? undefined,
    projectId: () => $auth.projectId ?? undefined,
    adminMode: () => isAdmin,
    owner: () => owner,
    autoRefresh: (): boolean => ar.active,
    onDeleted: () => onDeleted?.(),
    onClose: () => onClose?.(),
  });
  provideLoadbalancerDetailController(s);

  const ar = createAutoRefresh((force) => s.fetchAll(force), {
    storageKey: 'lb-detail-panel',
    invokeOnMount: false,
    defaultActive: true,
    defaultInterval: 15,
    intervalOptions: [10, 15, 30, 60],
  });

  $effect(() => {
    owner;
    if (lbId && (isAdmin || $auth.projectId) && untrack(() => $auth.token)) untrack(() => s.fetchAll());
  });
</script>

<div class="flex min-h-full flex-col {s.loading && !s.lb ? '' : 'p-6'}">
  <LoadBalancerDetailHeader {ar} {onClose} />

  {#if s.loading && !s.lb}
		<LoadingState variant="surface" label={t('lb.state.loadingInfo')} />
  {:else if s.error}
    <div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm">{s.error}</div>
  {:else if s.lb}
    {#if s.isErrored}
      <LoadBalancerErrorTree node={s.statusTree} />
    {/if}
    <LoadBalancerListenersSection />
    <LoadBalancerPoolsSection />
  {/if}
</div>
