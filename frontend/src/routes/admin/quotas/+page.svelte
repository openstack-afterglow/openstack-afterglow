<script lang="ts">
	import { page } from '$app/state';
	import AdminQuotasPage from '$lib/components/admin/quotas/AdminQuotasPage.svelte';

	const query = (name: string) => page.url.searchParams.get(name) ?? '';
</script>

<AdminQuotasPage tab={query('tab')} domain={query('domain')} project={query('project')} />
