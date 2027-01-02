<script lang="ts">
  import { onMount } from 'svelte';
  import { derived } from 'svelte/store';
  import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
  import { projectPermissions, serviceCapabilities } from '$lib/stores/servicePermissions';
  import { currentHubRunOwner, type HubRunOwner } from '$lib/api/palimpsestHubRun';
  import HubPublishedImages from './HubPublishedImages.svelte';

  let owner = $state.raw<HubRunOwner | null>(null);
  const ready = $derived(!!$projectPermissions.permissions && !$projectPermissions.loading && !$projectPermissions.error);
  const canRead = $derived(ready && $serviceCapabilities('palimpsest-inventory_reader'));
  const canWrite = $derived(canRead && $serviceCapabilities('palimpsest-publish_editor'));

  onMount(() => derived([auth, authReady, projectSwitching, logoutInProgress], currentHubRunOwner).subscribe(next => {
    // A token refresh keeps the owner, so a running deletion queue survives it.
    if (owner?.scope !== next?.scope) owner = next;
  }));
</script>

{#if owner && ready}
  {#key owner}<HubPublishedImages {owner} {canRead} {canWrite} />{/key}
{/if}
