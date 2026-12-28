<script lang="ts">
	import { page } from '$app/stores';
	import ReadingArticle from '$lib/components/docs/ReadingArticle.svelte';
	import { tutorialHref, tutorialMessages } from '$lib/services/catalog';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const locale = $derived(data.docsLocale);
	const copy = $derived(tutorialMessages[locale]);
	const article = $derived(data.article);
	const href = (path: string) => tutorialHref(path, locale, $page.url);
</script>

<ReadingArticle name={article.name} summary={article.summary} sections={article.sections} {locale}
	outline={article.sections} crumbs={[{ label: copy.title, href: href('') }, { label: data.service.name, href: href(data.service.id) }]}>
	{#snippet after()}
		<section class="reading-help" aria-labelledby="help-title">
			<h2 id="help-title">{copy.help}</h2>
			<a href="https://github.com/openstack-afterglow/openstack-afterglow/issues">{copy.issue} →</a>
		</section>
		<nav class="reading-pager" aria-label={copy.title}>
			<a rel="prev" href={href(data.previous ? `${data.service.id}/${data.previous.slug}` : '')}>← {copy.previous}: {data.previous?.name ?? copy.title}</a>
			{#if data.next}<a rel="next" href={href(`${data.service.id}/${data.next.slug}`)}>{copy.next}: {data.next.name} →</a>{/if}
		</nav>
	{/snippet}
</ReadingArticle>

<style>
	.reading-help { margin-top: 1.75rem; padding-inline: 1rem; border: 1px solid var(--color-line); border-radius: var(--radius-lg); background: var(--color-surface-base); }
	.reading-pager { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 0.5rem 1rem; margin-top: 1rem; }
	a { display: inline-flex; align-items: center; min-height: 2.75rem; color: var(--color-accent); text-decoration: underline; text-underline-offset: 0.25rem; }
</style>
