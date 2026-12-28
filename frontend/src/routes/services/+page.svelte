<script lang="ts">
	import { page } from '$app/stores';
	import { siteConfig } from '$lib/config/site';
	import { tutorialHref, tutorialMessages } from '$lib/services/catalog';
	import type { PageData } from './$types';
	let { data }: { data: PageData } = $props();
	const copy = $derived(tutorialMessages[data.docsLocale]);
</script>

<svelte:head>
	<title>{copy.title} | {$siteConfig.site_name}</title>
	<meta name="description" content={copy.intro} />
</svelte:head>
<header data-reading-opening>
	<h1>{copy.title}</h1>
	<p>{copy.intro}</p>
</header>
{#each data.services as service (service.id)}
	<section aria-labelledby={`service-${service.id}`}>
		<h2 id={`service-${service.id}`}>{service.name}</h2>
		<p>{service.pages[0].summary}</p>
		<ul>{#each service.pages as article (article.slug)}<li><a href={tutorialHref(`${service.id}/${article.slug}`, data.docsLocale, $page.url)}>{article.name}</a></li>{/each}</ul>
	</section>
{/each}

<style>
	header { padding: 0.5rem 0 2rem; border-bottom: 1px solid var(--color-line); }
	h1 { margin: 0 0 1rem; font: 500 clamp(1.5rem, 3vw, 2.25rem)/1.4 var(--font-display); color: var(--color-ink-0); }
	section { margin-block: 1.5rem; padding: 1.25rem; border: 1px solid var(--color-line); border-radius: var(--radius-lg); background: var(--color-surface-base); }
	h2 { margin-bottom: 0.5rem; font-weight: 600; }
	ul { display: flex; flex-wrap: wrap; column-gap: 1.25rem; margin-top: 0.75rem; }
	a { display: inline-flex; align-items: center; min-height: 2.75rem; color: var(--color-accent); text-decoration: underline; }
</style>
