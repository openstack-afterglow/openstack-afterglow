<script lang="ts">
  import CredentialManagement from '$lib/components/admin/credentials/CredentialManagement.svelte';
  import SelfServiceSwitch from '$lib/components/admin/credentials/SelfServiceSwitch.svelte';
  import { isAdmin, authReady, isMockAuthActive } from '$lib/stores/auth';
  import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
</script>

<CredentialManagement kind="user">
  {#snippet actions()}
    {#if !isMockAuthActive() && $authReady && $isAdmin}
      <TutorialStartButton tour="admin-user-credentials" compactOnMobile />
    {/if}
  {/snippet}
  {#snippet settings()}<SelfServiceSwitch kind="user" />{/snippet}
</CredentialManagement>
