<script lang="ts">
	import { onMount, tick } from 'svelte';
	import type { PageData } from './$types';
	import { siteConfig } from '$lib/config/site';
	import { inlineParts, itemsFor, releaseAnchor, type ReleaseKind } from '$lib/docs/changelog';
	import { fmt, refMessages } from '$lib/docs/ref';
	import Button from '$lib/components/ui/Button.svelte';

	let { data }: { data: PageData } = $props();
	const STEP = 15;
	const locale = $derived(data.docsLocale);
	const m = $derived(refMessages[locale]);
	const releases = $derived(data.releases);
	let shown = $state(STEP);
	const visible = $derived(releases.slice(0, shown));
	const kindLabel = $derived<Record<ReleaseKind, string>>({
		added: m.clAdded, changed: m.clChanged, fixed: m.clFixed, removed: m.clRemoved, deprecated: m.clDeprecated, security: m.clSecurity, other: m.clOther,
	});
	const dateFormat = $derived(new Intl.DateTimeFormat(locale, { dateStyle: 'long', timeZone: 'UTC' }));
	const dateOf = (date: string) => dateFormat.format(new Date(`${date}T00:00:00Z`));

	/** A link to an older version opens the list far enough to contain it. */
	async function revealHash() {
		const id = decodeURIComponent(location.hash.slice(1));
		if (!id.startsWith('v-')) return;
		const index = releases.findIndex(({ version }) => releaseAnchor(version) === id);
		if (index < 0) return;
		if (index >= shown) { shown = Math.ceil((index + 1) / STEP) * STEP; await tick(); }
		document.getElementById(id)?.scrollIntoView();
	}
	onMount(() => {
		void revealHash();
		window.addEventListener('hashchange', revealHash);
		return () => window.removeEventListener('hashchange', revealHash);
	});
</script>

<svelte:head>
	<title>{m.clTitle} | {$siteConfig.site_name}</title>
	<meta name="description" content={m.clSummary} />
</svelte:head>

<article class="notes" aria-labelledby="notes-title">
	<header class="heading" data-docs-opening>
		<h1 id="notes-title">{m.clTitle}</h1>
		<p class="summary">{m.clSummary} {fmt(m.clCount, { n: releases.length })}</p>
		<p class="note">{m.clLangNote}</p>
	</header>
	{#each visible as release (release.version)}
		<section id={releaseAnchor(release.version)} aria-labelledby={`${releaseAnchor(release.version)}-title`} class="release">
			<h2 id={`${releaseAnchor(release.version)}-title`}>
				<a href={`#${releaseAnchor(release.version)}`} aria-label={fmt(m.clVersionLink, { version: release.version })}>{release.version === 'Unreleased' ? m.clUnreleased : release.version}</a>
				{#if release.date}<time datetime={release.date}>{dateOf(release.date)}</time>{/if}
				{#if release.note}<span class="tag">{release.note}</span>{/if}
			</h2>
			{#each release.sections as section (`${section.kind}:${section.title ?? ''}`)}
				{@const items = itemsFor(section.items, locale)}
				{#if items.length}
					<h3>{section.kind === 'other' ? section.title : kindLabel[section.kind]}</h3>
					<ul>{#each items as item}<li lang={item.lang}>{#each inlineParts(item.text) as part}{#if part.code}<code>{part.text}</code>{:else if part.strong}<strong>{part.text}</strong>{:else}{part.text}{/if}{/each}</li>{/each}</ul>
				{/if}
			{:else}
				<p class="empty">{m.clEmpty}</p>
			{/each}
		</section>
	{/each}
	{#if shown < releases.length}
		<div class="more"><Button variant="secondary" class="min-h-11" onclick={() => { shown += STEP; }}>{fmt(m.clMore, { n: releases.length - shown })}</Button></div>
	{/if}
</article>

<style>
	.notes { min-width: 0; max-width: 56rem; font-size: 0.875rem; line-height: 1.8; overflow-wrap: anywhere; }
	.heading { padding: 0 0 0.5rem; border-bottom: 1px solid var(--color-line); }
	h1 { margin: 0; color: var(--color-ink-0); font-family: var(--font-display); font-size: clamp(1.375rem, 2.4vw, 1.75rem); font-weight: 500; line-height: 1.3; letter-spacing: -0.025em; }
	.summary { margin: 0.25rem 0 0; font-size: 0.8125rem; line-height: 1.6; max-inline-size: 72ch; color: var(--color-ink-2); }
	.note { margin: 0.25rem 0 0; color: var(--color-ink-2); font-size: 0.75rem; }
	.release { padding-block: 1.5rem; border-bottom: 1px solid var(--color-line); scroll-margin-top: 5.5rem; }
	h2 { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0.25rem 0.875rem; margin: 0 0 0.5rem; color: var(--color-ink-0); font-size: 1.25rem; font-weight: 600; line-height: 1.5; }
	h2 a { color: inherit; text-decoration: none; }
	h2 a:hover { text-decoration: underline; text-underline-offset: 0.25rem; }
	h2 time, .tag { color: var(--color-ink-2); font-size: 0.8125rem; font-weight: 400; }
	h3 { margin: 1rem 0 0.25rem; color: var(--color-ink-1); font-size: 0.8125rem; font-weight: 600; }
	ul { margin: 0; padding-left: 1.25rem; list-style: disc; }
	li { margin-block: 0.375rem; padding-left: 0.25rem; max-inline-size: 76ch; }
	code { font-family: var(--font-mono); font-size: 0.8125rem; }
	.empty { color: var(--color-ink-2); }
	.more { padding-block: 1.5rem; }
	a:focus-visible { outline: none; box-shadow: var(--focus-ring); border-radius: var(--radius-md); }
</style>
