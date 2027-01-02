<script lang="ts">
  import CredentialManagement from '$lib/components/admin/credentials/CredentialManagement.svelte';
  import SelfServiceSwitch from '$lib/components/admin/credentials/SelfServiceSwitch.svelte';
  import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
</script>

<CredentialManagement kind="application">
  {#snippet actions()}
    <TutorialStartButton tour="admin-application-credentials" compactOnMobile />
  {/snippet}
  {#snippet settings()}<SelfServiceSwitch kind="application" />{/snippet}
</CredentialManagement>
