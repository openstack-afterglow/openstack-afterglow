<script lang="ts">
  import PageShell from '$lib/components/ui/PageShell.svelte';
  import { page } from '$app/state';
  import InstanceDetailPanel from '$lib/components/InstanceDetailPanel.svelte';
  import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
  import { tourAvailability } from '$lib/tutorial/access';
  import { tutorialViewport } from '$lib/tutorial/viewport';
  import { onDestroy } from 'svelte';
  import { pageUrlStore } from '$lib/utils/pageUrlStore';
  import { invalidateInstanceDetailSelection } from '$lib/stores/instanceDetailController.svelte';
  const unsubscribeSelection = pageUrlStore().subscribe(invalidateInstanceDetailSelection);
  onDestroy(unsubscribeSelection);

  const instanceId = $derived(page.params.id!);
  const instanceDetailTourAvailable = tourAvailability('instance-detail-delete');
</script>

<PageShell>
  <!-- Route-only entry: the slide panel and admin detail reuse InstanceDetailPanel without this tour.
       Tutorials are tablet-and-up, so mobile omits the empty row and the instance name stays on top. -->
  {#if tutorialViewport.current && $instanceDetailTourAvailable}
    <div class="mb-3 flex justify-end">
      <TutorialStartButton tour="instance-detail-delete" compactOnMobile />
    </div>
  {/if}
  <InstanceDetailPanel {instanceId} />
</PageShell>
