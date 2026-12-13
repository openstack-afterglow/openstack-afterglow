<script lang="ts">
  import { onMount } from 'svelte';
  import { derived } from 'svelte/store';
  import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
  import { projectPermissions, serviceCapabilities } from '$lib/stores/servicePermissions';
  import { currentHubRunOwner, type HubRunOwner } from '$lib/api/palimpsestHubRun';
  import { t } from '$lib/i18n/ns/palimpsest-hub-run';
  import Alert from '$lib/components/ui/Alert.svelte';
  import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import HubBuildRunWorkspace from './HubBuildRunWorkspace.svelte';

  let { active }: { active: boolean } = $props();
  let owner = $state.raw<HubRunOwner | null>(null);
  const ready = $derived(!!$projectPermissions.permissions && !$projectPermissions.loading && !$projectPermissions.error);
  const canRead = $derived(ready && $serviceCapabilities('palimpsest-inventory_reader'));
  const canWrite = $derived(canRead && $serviceCapabilities('palimpsest-publish_editor'));

  onMount(() => derived([auth, authReady, projectSwitching, logoutInProgress], currentHubRunOwner).subscribe(next => {
    // New object only on a logical owner change, including same-tick A → B → A.
    if (owner?.scope !== next?.scope) owner = next;
  }));
</script>

{#if active && !owner}
  <Alert tone="info">{t('noIdentity')}</Alert>
{:else if active && $projectPermissions.error}
  <Alert tone="danger">{$projectPermissions.error}</Alert>
{:else if active && !ready}
  <LoadingState variant="section" />
{:else if active && !canRead}
  <Alert tone="warning">{t('denied')}</Alert>
{/if}
{#if owner}
  {#key owner}
    {@const mountedOwner = owner}
    <HubBuildRunWorkspace owner={mountedOwner} {active} {canRead} {canWrite} isCurrent={() => owner === mountedOwner} />
  {/key}
{/if}
