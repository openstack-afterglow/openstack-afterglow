<script lang="ts">
	import { page } from '$app/stores';
	import Button from '$lib/components/ui/Button.svelte';
	import ReadingArticle from '$lib/components/docs/ReadingArticle.svelte';
	import { siteConfig } from '$lib/config/site';
	import { docsHref, docsMessages } from '$lib/docs/locales';
	import { docsOutline } from '$lib/docs/reading';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const guide = $derived(data.guide);
	const locale = $derived(data.docsLocale);
	const messages = $derived(docsMessages[locale]);
</script>

<ReadingArticle name={guide.name} title={guide.title} browserTitle={`${guide.name} · ${messages.guideTitle}`} summary={guide.summary} sections={guide.sections} {locale}
	crumbs={[{ label: 'Docs', href: docsHref(undefined, locale, $page.url) }]} outline={docsOutline(guide, messages)}>
	{#snippet before()}
		<section id="prerequisites" aria-labelledby="prerequisites-title">
			<h2 id="prerequisites-title">{messages.prerequisites}</h2>
			<ul class="prerequisites-list">{#each guide.prerequisites as prerequisite}<li>{prerequisite}</li>{/each}</ul>
		</section>
	{/snippet}
	{#snippet after()}
		<section id="console" aria-labelledby="console-title">
			<h2 id="console-title">{messages.consoleUsage}</h2>
			<p>{messages.consoleNote}</p>
			<div class="console-actions">
				{#each guide.consoleLinks as link (link.href)}
					{@const enabled = !link.service || Boolean(($siteConfig.services as Record<string, boolean>)[link.service])}
					<div>
						<Button variant="secondary" href={link.href} disabled={!enabled} class="min-h-11">{link.label} →</Button>
						{#if link.description}<p class="service-note">{link.description}</p>{/if}
						{#if !enabled}<p class="service-note">{messages.serviceUnavailable}</p>{/if}
					</div>
				{/each}
			</div>
		</section>
		<section id="related" aria-labelledby="related-title">
			<h2 id="related-title">{messages.related}</h2>
			<ul class="related-guides">{#each data.relatedGuides as related (related.slug)}<li><a href={docsHref(related.slug, locale, $page.url)}><strong>{related.name}</strong><span>{related.title}</span><span aria-hidden="true">→</span></a></li>{/each}</ul>
			{#if guide.externalLinks}<h3 class="official-heading">{messages.official}</h3><ul class="content-links">{#each guide.externalLinks as link (link.href)}<li><a href={link.href} target="_blank" rel="noreferrer">{link.label} →</a>{#if link.description}<p>{link.description}</p>{/if}</li>{/each}</ul>{/if}
		</section>
	{/snippet}
</ReadingArticle>

<style>
	.content-links { display: grid; gap: 0.5rem; padding: 0; list-style: none; }
	.content-links li { margin: 0; padding: 0; }
	.content-links a { display: inline-flex; min-height: 2.75rem; align-items: center; color: var(--color-accent); font-size: 0.8125rem; text-decoration: underline; text-underline-offset: 0.25rem; }
	.content-links p { margin: 0; color: var(--color-ink-2); font-size: 0.8125rem; }
	.console-actions { display: flex; flex-wrap: wrap; gap: 1rem; margin-top: 1rem; }
	.service-note { max-width: 15rem; margin: 0.5rem 0 0; color: var(--color-ink-2); font-size: 0.75rem; line-height: 1.6; }
	.related-guides { margin: 1rem 0; padding: 0; list-style: none; border: 1px solid var(--color-line); border-radius: var(--radius-lg); background: var(--color-surface-base); overflow: hidden; }
	.related-guides li { margin: 0; padding: 0; border-bottom: 1px solid var(--color-line); }
	.related-guides li:last-child { border-bottom: 0; }
	.related-guides a { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 0.25rem 1rem; padding: 0.875rem 1rem; color: var(--color-ink-1); text-decoration: none; }
	.related-guides a:hover { background: var(--color-surface-selected); }
	.related-guides strong { color: var(--color-ink-0); font-size: 0.8125rem; font-weight: 600; }
	.related-guides span:first-of-type { grid-column: 1; color: var(--color-ink-2); font-size: 0.8125rem; }
	.related-guides span:last-of-type { grid-column: 2; grid-row: 1 / 3; align-self: center; }
	.official-heading { margin-top: 1.5rem; }
	a:focus-visible { outline: none; border-radius: var(--radius-md); box-shadow: var(--focus-ring); }
	.prerequisites-list { list-style: disc; padding-inline-start: 1.5rem; }
</style>
