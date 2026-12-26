<script lang="ts">
	import { page } from '$app/stores';
	import HttpErrorState, { httpErrorTitle } from '$lib/components/ui/HttpErrorState.svelte';
	import { siteConfig } from '$lib/config/site';
	import { isLoggedIn } from '$lib/stores/auth';
	import { httpErrorHomeHref } from '$lib/utils/httpErrorPresentation';

	/** Route `+error.svelte` body: `page` for the root boundary, `embedded` inside a console layout's `main`. */
	let { layout = 'page' }: { layout?: 'page' | 'embedded' } = $props();
</script>

<svelte:head><title>{httpErrorTitle($page.status)} | {$siteConfig.site_name}</title></svelte:head>
<HttpErrorState
	{layout}
	status={$page.status}
	errorId={$page.error?.errorId}
	homeHref={httpErrorHomeHref($page.url.pathname, $isLoggedIn)}
/>
