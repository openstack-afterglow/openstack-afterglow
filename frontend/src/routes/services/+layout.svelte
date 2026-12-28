<script lang="ts">
	import type { Snippet } from 'svelte';
	import { page } from '$app/stores';
	import type { LayoutData } from './$types';
	import ReadingShell from '$lib/components/docs/ReadingShell.svelte';
	import { docsContentHref } from '$lib/docs/locales';
	import { tutorialHref, tutorialMessages } from '$lib/services/catalog';
	import type { TutorialPage } from '$lib/services/hpc';

	let { children, data }: { children: Snippet; data: LayoutData } = $props();
	const locale = $derived(data.docsLocale);
	const copy = $derived(tutorialMessages[locale]);
	const groups = $derived(data.services.map((service) => ({
		label: service.name,
		links: service.pages.map((article) => ({
			label: article.name, href: tutorialHref(`${service.id}/${article.slug}`, locale, $page.url),
			current: $page.params.service === service.id && $page.params.slug === article.slug,
		})),
	})));
	const outline = $derived(($page.data.article as TutorialPage | undefined)?.sections.map(({ id, title }) => ({ id, title })) ?? []);
</script>

<ReadingShell {locale} title={copy.title} {groups} {outline} localeOptions={['ko', 'en']} closeLabel={copy.close} publicNote={false}
	home={{ label: copy.title, href: tutorialHref('', locale, $page.url), current: $page.url.pathname === '/services' }}
	alternate={{ label: copy.docs, href: docsContentHref('/docs', locale, $page.url) }}>
	{@render children()}
</ReadingShell>
