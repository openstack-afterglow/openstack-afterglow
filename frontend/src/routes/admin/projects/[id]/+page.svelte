<script lang="ts">
  import { isSeparatedKind } from '$lib/stores/separatedSpace';
  import DomainScope from '$lib/components/admin/domains/DomainScope.svelte';
  import AdminProjectDetailPage from '$lib/components/admin/projects/AdminProjectDetailPage.svelte';
</script>

<DomainScope>
  {#snippet children(domainId, domainName, domain)}
    <AdminProjectDetailPage {domainId} {domainName} readOnly={isSeparatedKind(domain.kind)} />
  {/snippet}
</DomainScope>
