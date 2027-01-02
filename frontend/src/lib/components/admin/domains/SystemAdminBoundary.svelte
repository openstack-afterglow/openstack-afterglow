<script lang="ts">
  import { onDestroy } from 'svelte';
  import type { Snippet } from 'svelte';
  import { get } from 'svelte/store';
  import { auth, authReady, projectSwitching } from '$lib/stores/auth';
  import PageShell from '$lib/components/ui/PageShell.svelte';
  import Alert from '$lib/components/ui/Alert.svelte';
  import { t } from '$lib/i18n/ns/domain-admin';

  /** Mounts a cross-domain page only for a verified system administrator and remounts it when that identity changes. */
  let { children }: { children: Snippet } = $props();
  let revision = $state(0);
  let observed = '';
  function changed() {
    const state = get(auth);
    const next = JSON.stringify([state.sessionId, state.userId, state.identityDomainId, state.domainId, state.projectId, state.isDomainManager, state.isSystemAdmin, !!state.token, get(authReady), get(projectSwitching)]);
    if (next === observed) return;
    observed = next;
    revision += 1;
  }
  const unsubscribers = [auth.subscribe(changed), authReady.subscribe(changed), projectSwitching.subscribe(changed)];
  onDestroy(() => { for (const unsubscribe of unsubscribers) unsubscribe(); });
</script>

{#if $authReady && !$projectSwitching}
  {#if $auth.isSystemAdmin && $auth.token}
    {#key revision}{@render children()}{/key}
  {:else}
    <PageShell><Alert>{t('scope.denied')}</Alert></PageShell>
  {/if}
{/if}
