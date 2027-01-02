<script lang="ts">
	import { page } from '$app/state';
	import DomainIamConsole from '$lib/components/iam/DomainIamConsole.svelte';
</script>

<DomainIamConsole view="quotas" project={page.url.searchParams.get('project') ?? ''} />
