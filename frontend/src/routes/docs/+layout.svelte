<script lang="ts">
	import type { Snippet } from 'svelte';
	import { page } from '$app/stores';
	import type { LayoutData } from './$types';
	import ReadingShell from '$lib/components/docs/ReadingShell.svelte';
	import { docsHref, docsMessages } from '$lib/docs/locales';
	import { docsOutline } from '$lib/docs/reading';
	import { tutorialHref, tutorialLocale, tutorialMessages } from '$lib/services/catalog';

	let { children, data }: { children: Snippet; data: LayoutData } = $props();
	const locale = $derived(data.docsLocale);
	const messages = $derived(docsMessages[locale]);
	const groups = $derived(messages.categories.map((category) => ({
		label: category.label,
		links: data.docsNavigationGuides.filter((guide) => guide.category === category.id).map((guide) => ({
			label: guide.name, href: docsHref(guide.slug, locale, $page.url), current: $page.params.slug === guide.slug,
		})),
	})));
	const outline = $derived($page.data.guide ? docsOutline($page.data.guide, messages) : []);
	const serviceLocale = $derived(tutorialLocale(locale));
</script>

<ReadingShell {locale} title="Docs" {groups} {outline}
	home={{ label: messages.docsHome, href: docsHref(undefined, locale, $page.url), current: $page.url.pathname === '/docs' }}
	alternate={{ label: tutorialMessages[serviceLocale].title, href: tutorialHref('', serviceLocale, $page.url) }}>
	{@render children()}
</ReadingShell>
