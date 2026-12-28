<script lang="ts">
	import { page } from '$app/stores';
	import type { PageData } from './$types';
	import McpSelector from '$lib/components/docs/McpSelector.svelte';
	import { siteConfig } from '$lib/config/site';
	import { refMessages } from '$lib/docs/ref';

	let { data }: { data: PageData } = $props();
	const locale = $derived(data.docsLocale);
	const m = $derived(refMessages[locale]);
</script>

<svelte:head>
	<title>{m.selTitle} · {m.mcpTitle} | {$siteConfig.site_name}</title>
	<meta name="description" content={m.selSummary} />
</svelte:head>

<article class="ref" aria-labelledby="ref-title">
	<header class="heading" data-docs-opening>
		<h1 id="ref-title">{m.selTitle}</h1>
		<p class="summary">{m.selSummary}</p>
	</header>
	{#key $page.url.search}<McpSelector {locale} />{/key}
</article>

<style>
	.ref { min-width: 0; max-width: 64rem; }
	.heading { padding: 0 0 0.5rem; }
	h1 { margin: 0; color: var(--color-ink-0); font-family: var(--font-display); font-size: clamp(1.375rem, 2.4vw, 1.75rem); font-weight: 500; line-height: 1.3; letter-spacing: -0.025em; }
	.summary { margin: 0.25rem 0 0; font-size: 0.8125rem; line-height: 1.6; max-inline-size: 72ch; color: var(--color-ink-2); font-size: 0.875rem; line-height: 1.8; }
</style>
