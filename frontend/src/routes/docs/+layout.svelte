<script lang="ts">
	import { onMount } from 'svelte';
	import type { Snippet } from 'svelte';
	import type { LayoutData } from './$types';
	import { afterNavigate, beforeNavigate } from '$app/navigation';
	import { page } from '$app/stores';
	import Button from '$lib/components/ui/Button.svelte';
	import { siteConfig } from '$lib/config/site';
	import { resolveLandingLogoPath } from '$lib/config/brandAssets';
	import { auth, isLoggedIn } from '$lib/stores/auth';
	import { resolvedTheme } from '$lib/stores/theme';
	import { docsHref, docsLanguageHref, docsMessages } from '$lib/docs/locales';
	import LocaleSelect from '$lib/i18n/LocaleSelect.svelte';
	import DocsArticleEnd from '$lib/components/docs/DocsArticleEnd.svelte';
	import DocsBottomBar from '$lib/components/docs/DocsBottomBar.svelte';
	import { floatingHeader, focusSearchOnSlash, pageList, revealCurrentPage, scrollListBy, spyHeadings } from '$lib/docs/layoutBehaviour';
	import { articleOutline, docsPager, indexOutline, type DocsOutlineItem, type DocsPagerLink } from '$lib/docs/structure';
	import { refMessages } from '$lib/docs/ref';
	import { CHANGELOG_PATH, docsPathHref, docsTabFor, MCP_BASE, mcpPages } from '$lib/docs/ref/pages';
	import { releaseAnchor } from '$lib/docs/changelog';
	import { tutorialHref, tutorialLocale, tutorialMessages } from '$lib/services/catalog';
	import ThemeSelect from '$lib/components/ThemeSelect.svelte';

	let { children, data }: { children: Snippet; data: LayoutData } = $props();
	const locale = $derived(data.docsLocale);
	const messages = $derived(docsMessages[locale]);
	const docCategories = $derived(messages.categories);
	const docGuides = $derived(data.docsNavigationGuides);
	const consoleLabel = $derived($isLoggedIn ? messages.consoleReturn : messages.consoleAccess);
	let themeReady = $state(false);
	let list = $state<HTMLDivElement>();
	let languageOpen = $state(false);
	onMount(() => { themeReady = true; });
	// Anchor links scroll smoothly; a change of page must jump to its top at once.
	beforeNavigate(({ from, to }) => {
		if (from?.url.pathname !== to?.url.pathname) document.documentElement.style.scrollBehavior = 'auto';
	});
	afterNavigate(() => {
		languageOpen = false;
		if (list) revealCurrentPage(list);
		requestAnimationFrame(() => document.documentElement.style.removeProperty('scroll-behavior'));
	});
	const consoleHref = $derived($page.data.mockup?.active ? $page.data.mockup.homePath : ($isLoggedIn ? ($auth.projectId ? '/dashboard' : '/select-project') : '/login'));
	const logoPath = $derived(resolveLandingLogoPath($siteConfig, themeReady ? $resolvedTheme : 'dark'));
	const currentSlug = $derived($page.params.slug);
	// The error page has neither, so it gets no outline and no end-of-article block.
	const article = $derived($page.status === 200 ? $page.data.guide : undefined);
	const isHome = $derived($page.status === 200 && !currentSlug && Boolean($page.data.guides));
	const tab = $derived(docsTabFor($page.url.pathname));
	const ref = $derived(refMessages[locale]);
	const tabs = $derived([
		{ id: 'guide', label: ref.tabGuide, href: docsHref(undefined, locale, $page.url) },
		{ id: 'mcp', label: ref.tabMcp, href: docsPathHref(MCP_BASE, locale, $page.url) },
		{ id: 'changelog', label: ref.tabChangelog, href: docsPathHref(CHANGELOG_PATH, locale, $page.url) },
	]);
	// MCP and release-note pages name their own outline; guides derive it from their sections.
	const customOutline = $derived($page.status === 200 ? ($page.data.docsOutline as DocsOutlineItem[] | undefined) : undefined);
	const outline = $derived(customOutline ?? (article ? articleOutline(article, locale) : isHome ? indexOutline(locale) : []));
	const hasOutline = $derived(Boolean(article) || Boolean(customOutline?.length));
	const refPages = $derived(tab === 'mcp' ? mcpPages(locale, $page.url) : []);
	const refPager = $derived.by((): { previous?: DocsPagerLink; next?: DocsPagerLink } => {
		const index = refPages.findIndex(({ href }) => href.split('?')[0] === $page.url.pathname);
		if (index < 0) return {};
		return { previous: refPages[index - 1], next: refPages[index + 1] };
	});
	const pager = $derived(tab === 'guide' ? docsPager(article ? currentSlug : undefined, docGuides, locale, $page.url) : refPager);
	const versions = $derived(tab === 'changelog' && $page.status === 200 ? ($page.data.changelogVersions as string[] | undefined) ?? [] : []);
	const showEnd = $derived(Boolean(article) || isHome || (tab !== 'guide' && $page.status === 200));
	let currentSection = $state<string>();
	$effect(() => {
		const ids = outline.map(({ id }) => id);
		currentSection = undefined;
		return spyHeadings(ids, (id) => { currentSection = id; });
	});
</script>


{#snippet navigation()}
	{#if tab === 'mcp'}
		<nav aria-label={ref.tabMcp} class="docs-navigation">
			{#each refPages as item, index (item.key)}
				{#if index === 2}<div class="nav-group"><p>{ref.navServices}</p></div>{/if}
				<a href={item.href} class:current={item.href.split('?')[0] === $page.url.pathname} aria-current={item.href.split('?')[0] === $page.url.pathname ? 'page' : undefined}>{item.title}</a>
			{/each}
		</nav>
	{:else if tab === 'changelog'}
		<nav aria-label={ref.navChangelog} class="docs-navigation">
			{#each versions as version (version)}
				<a href={`#${releaseAnchor(version)}`}>{version === 'Unreleased' ? ref.clUnreleased : version}</a>
			{/each}
		</nav>
	{:else}
	<nav aria-label={messages.serviceDocs} class="docs-navigation">
		<a href={docsHref(undefined, locale, $page.url)} aria-current={!currentSlug && $page.url.pathname === '/docs' ? 'page' : undefined} class:current={!currentSlug && $page.url.pathname === '/docs'}>{messages.docsHome}</a>
		<a href={tutorialHref('', tutorialLocale(locale), $page.url)}>{tutorialMessages[tutorialLocale(locale)].title}</a>
		{#each docCategories as category (category.id)}
			<div class="nav-group">
				<p>{category.label}</p>
				{#each docGuides.filter((guide) => guide.category === category.id) as guide (guide.slug)}
					<a href={docsHref(guide.slug, locale, $page.url)} class:current={currentSlug === guide.slug} aria-current={currentSlug === guide.slug ? 'page' : undefined}>{guide.name}</a>
				{/each}
			</div>
		{/each}
	</nav>
	{/if}
{/snippet}

<svelte:window onkeydown={focusSearchOnSlash} />

<div class="docs-shell" lang={locale}>
	<a href="#main-content" class="docs-skip" onclick={() => document.getElementById('main-content')?.focus()}>{messages.skip}</a>
	<div class="docs-header-slot">
		<header class="docs-header" use:floatingHeader>
			<div class="header-inner">
				<a class="docs-brand" href="/" title={messages.homeTitle}>
					<img src={logoPath} alt="" width="28" height="28" />
					<span>{$siteConfig.site_name}</span>
				</a>
				<a class="docs-label" href={docsHref(undefined, locale, $page.url)}>Docs</a>
				<div class="header-actions">
					<a class="home-link" href="/">{messages.home}</a>
					<LocaleSelect id="docs-locale" variant="labelled" {locale} label={messages.language} href={(language) => docsLanguageHref($page.url, language)} bind:open={languageOpen} />
					<ThemeSelect id="docs-theme" {locale} />
					<Button variant="primary" href={consoleHref} ariaLabel={consoleLabel} title={consoleLabel} class="min-h-11 min-w-11">
						<svg class="console-icon size-4" fill="none" stroke="currentColor" stroke-width="1.5" viewBox="0 0 24 24" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" d="M8 3H4v18h4M12 8l4 4-4 4M8 12h12" /></svg>
						<span class="console-label">{consoleLabel}</span>
					</Button>
				</div>
			</div>
		</header>
	</div>
	<div class="docs-frame" class:has-outline={hasOutline}>
		<nav class="docs-tabs" aria-label={ref.tabsLabel}>
			{#each tabs as item (item.id)}
				<a href={item.href} class:current={tab === item.id} aria-current={tab === item.id ? 'page' : undefined}>{item.label}</a>
			{/each}
		</nav>
		<aside class="docs-sidebar" aria-label={messages.navigation}>
			<div class="docs-list" bind:this={list} use:pageList>
				<div>
					{@render navigation()}
					<p class="sidebar-note">{messages.publicNote[0]}<br />{messages.publicNote[1]}</p>
				</div>
			</div>
			<button type="button" class="list-more list-more-up" tabindex="-1" aria-hidden="true" onclick={() => list && scrollListBy(list, -1)}>↑</button>
			<button type="button" class="list-more list-more-down" tabindex="-1" aria-hidden="true" onclick={() => list && scrollListBy(list, 1)}>↓</button>
		</aside>
		<div class="docs-workspace">
			<main id="main-content" tabindex="-1">{@render children()}</main>
			{#if showEnd}<DocsArticleEnd {locale} previous={pager.previous} next={pager.next} />{/if}
		</div>
		{#if hasOutline}
			<aside class="docs-outline" aria-label={messages.toc}>
				<p>{messages.inThisArticle}</p>
				<nav aria-label={messages.toc}>
					<ul>{#each outline as item (item.id)}<li><a href={`#${item.id}`} aria-current={currentSection === item.id ? 'location' : undefined}>{item.title}</a></li>{/each}</ul>
				</nav>
			</aside>
		{/if}
	</div>
	<footer class="docs-footer"><span>{$siteConfig.site_name} · {messages.userDocs}</span><a href="/">{messages.backHome} →</a></footer>
	<DocsBottomBar {locale} pages={navigation} {outline} current={currentSection} />
</div>

<style>
	.docs-shell { --docs-header-height: 4rem; --docs-sticky-top: 5.5rem; display: flex; flex-direction: column; min-height: 100dvh; background: var(--color-surface-canvas); color: var(--color-ink-1); }
	.docs-skip { position: fixed; top: 0.75rem; left: 1rem; z-index: var(--z-command); padding: 0.75rem 1rem; border-radius: var(--radius-md); background: var(--color-surface-raised); color: var(--color-ink-0); transform: translateY(-200%); }
	.docs-skip:focus-visible { transform: translateY(0); box-shadow: var(--focus-ring); }
	/* The slot keeps the header's place in the page while the header floats. */
	.docs-header-slot { height: var(--docs-header-height); }
	.docs-header { position: relative; z-index: var(--z-header); height: var(--docs-header-height); background: transparent; }
	.docs-header:global(:is([data-state='entering'], [data-state='floating'], [data-state='leaving'])) { position: fixed; top: 0.5rem; right: 0.5rem; left: 0.5rem; height: 3.5rem; max-width: var(--app-content-max-width); margin-inline: auto; border-radius: var(--radius-lg); background: color-mix(in oklab, var(--color-surface-base) 76%, transparent); -webkit-backdrop-filter: blur(18px); backdrop-filter: blur(18px); box-shadow: 0 8px 28px rgb(0 0 0 / 14%); }
	.docs-header:global([data-state='entering']) { animation: docs-header-in 320ms ease-out both; }
	.docs-header:global([data-state='leaving']) { animation: docs-header-out 120ms ease-in both; }
	@keyframes docs-header-in { from { opacity: 0; filter: blur(8px); transform: translateY(-24px); } }
	@keyframes docs-header-out { to { opacity: 0; filter: blur(8px); transform: translateY(-24px); } }
	.header-inner { display: flex; width: 100%; height: 100%; max-width: var(--app-content-max-width); align-items: center; gap: 0.75rem; margin-inline: auto; padding: 0.5rem 1rem; }
	.docs-brand { display: flex; min-width: 0; align-items: center; gap: 0.625rem; color: var(--color-ink-0); font-size: 0.875rem; font-weight: 600; text-decoration: none; }
	.docs-brand img { flex-shrink: 0; object-fit: contain; }
	.docs-brand span { display: none; overflow: hidden; max-width: 10rem; text-overflow: ellipsis; white-space: nowrap; }
	.docs-label { display: none; border-left: 1px solid var(--color-line); padding-left: 0.75rem; color: var(--color-ink-0); font-size: 0.875rem; font-weight: 600; text-decoration: none; }
	.header-actions { display: flex; margin-left: auto; flex-shrink: 0; align-items: center; gap: 0.5rem; }
	.home-link { display: none; min-height: 2.75rem; align-items: center; color: var(--color-ink-2); font-size: 0.8125rem; text-decoration: none; }
	.console-label { display: none; }
	.docs-shell:is(:lang(ja), :lang(zh-CN)) :global(:is(h1, h2, h3, p, a, li)) { word-break: normal; overflow-wrap: anywhere; }
	.docs-frame { display: grid; flex: 1; align-content: start; width: 100%; max-width: var(--app-content-max-width); gap: 1.5rem; margin-inline: auto; padding: 1rem; }
	.docs-tabs { grid-column: 1 / -1; display: flex; gap: 0.25rem; overflow-x: auto; overflow-y: hidden; margin: -0.75rem 0 -1rem; border-bottom: 1px solid var(--color-line); scrollbar-width: none; }
	.docs-tabs::-webkit-scrollbar { display: none; }
	.docs-tabs a { display: flex; min-height: 2.75rem; flex-shrink: 0; align-items: center; margin-bottom: -1px; border-bottom: 2px solid transparent; padding: 0 0.875rem; color: var(--color-ink-2); font-size: 0.8125rem; text-decoration: none; }
	.docs-tabs a:hover { color: var(--color-ink-0); }
	.docs-tabs a.current { border-bottom-color: var(--color-accent); color: var(--color-ink-0); font-weight: 600; }
	.docs-sidebar { display: none; }
	.docs-workspace { min-width: 0; }
	.docs-navigation { display: flex; flex-direction: column; gap: 0.25rem; font-size: 0.8125rem; }
	.docs-navigation a { display: flex; min-height: 2.75rem; align-items: center; border-radius: var(--radius-md); padding: 0.5rem 0.75rem; color: var(--color-ink-2); text-decoration: none; transition: background var(--motion-duration-fast) var(--motion-ease-standard), color var(--motion-duration-fast) var(--motion-ease-standard); }
	.docs-navigation a:hover { background: var(--color-surface-sunken); color: var(--color-ink-0); }
	.docs-navigation a.current { background: var(--color-surface-selected); color: var(--color-ink-0); font-weight: 600; }
	.nav-group { margin-top: 1.25rem; }
	.nav-group p { margin: 0 0 0.375rem; padding-inline: 0.75rem; color: var(--color-ink-1); font-size: 0.75rem; font-weight: 600; }
	.sidebar-note { margin: 1.5rem 0 0; border-top: 1px solid var(--color-line); padding: 1rem 0.75rem; color: var(--color-ink-2); font-size: 0.75rem; line-height: 1.6; }
	main { min-width: 0; scroll-margin-top: var(--docs-sticky-top); }
	.docs-shell :global(:is(h2[id], h3[id], section[id])) { scroll-margin-top: var(--docs-sticky-top); }
	.docs-outline, .list-more { display: none; }
	main:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.docs-footer { display: flex; flex-wrap: wrap; gap: 0.75rem 1.5rem; justify-content: space-between; align-items: center; width: calc(100% - 2rem); max-width: calc(var(--app-content-max-width) - 3rem); margin: 3rem auto 0; border-top: 1px solid var(--color-line); padding-block: 1rem; color: var(--color-ink-2); font-size: 0.75rem; }
	.docs-footer a { display: inline-flex; min-height: 2.75rem; align-items: center; color: var(--color-ink-1); text-decoration: none; }
	a:focus-visible { outline: none; box-shadow: var(--focus-ring); border-radius: var(--radius-md); }
	@media (min-width: 40rem) { .docs-brand span, .docs-label, .console-label { display: block; } .console-icon { display: none; } }
	@media (min-width: 48rem) {
		.header-inner { padding-inline: 1.5rem; }
		.home-link { display: flex; }
		.docs-frame { grid-template-columns: 14rem minmax(0, 1fr); padding: 1.5rem; gap: 2rem; }
		.docs-sidebar { position: sticky; top: var(--docs-sticky-top); display: flex; flex-direction: column; align-self: start; max-height: calc(100dvh - var(--docs-sticky-top) - 1rem); }
		.docs-list { --clear-top: 0px; --fade-top: 0px; --clear-bottom: 0px; --fade-bottom: 0px; min-height: 0; overflow-y: auto; overscroll-behavior: contain; scrollbar-width: none; scroll-padding-block: 2.5rem 3.5rem; -webkit-mask-image: linear-gradient(to bottom, transparent var(--clear-top), var(--color-ink-0) var(--fade-top), var(--color-ink-0) calc(100% - var(--fade-bottom)), transparent calc(100% - var(--clear-bottom))); mask-image: linear-gradient(to bottom, transparent var(--clear-top), var(--color-ink-0) var(--fade-top), var(--color-ink-0) calc(100% - var(--fade-bottom)), transparent calc(100% - var(--clear-bottom))); }
		.docs-list::-webkit-scrollbar { display: none; }
		.docs-list:global([data-more-above]) { --clear-top: 8px; --fade-top: 40px; }
		.docs-list:global([data-more-below]) { --clear-bottom: 10px; --fade-bottom: 56px; }
	}
	@media (min-width: 48rem) and (hover: hover) and (pointer: fine) {
		.list-more { position: absolute; left: 50%; width: 1.75rem; height: 1.75rem; transform: translateX(-50%); border: 1px solid var(--color-line); border-radius: 999px; background: var(--color-surface-raised); color: var(--color-ink-1); font-size: 0.75rem; cursor: pointer; }
		.list-more-up { top: 0; }
		.list-more-down { bottom: 0; }
		.docs-list:global([data-more-above]) ~ .list-more-up, .docs-list:global([data-more-below]) ~ .list-more-down { display: block; }
	}
	@media (min-width: 64rem) {
		.docs-frame.has-outline { grid-template-columns: 14rem minmax(0, 1fr) 10rem; }
		.docs-outline { position: sticky; top: var(--docs-sticky-top); display: block; align-self: start; max-height: calc(100dvh - var(--docs-sticky-top) - 1rem); overflow-y: auto; scrollbar-width: thin; }
		.docs-outline > p { margin: 0 0 0.75rem; padding-left: 0.625rem; color: var(--color-ink-1); font-size: 0.75rem; font-weight: 600; }
		.docs-outline ul { margin: 0; padding: 0; list-style: none; }
		.docs-outline a { display: flex; min-height: 2.75rem; align-items: center; border-left: 2px solid var(--color-line); padding: 0.375rem 0.5rem; color: var(--color-ink-2); font-size: 0.75rem; line-height: 1.6; text-decoration: none; overflow-wrap: anywhere; }
		.docs-outline a:hover { color: var(--color-ink-0); background: var(--color-surface-sunken); }
		.docs-outline a[aria-current='location'] { border-left-color: var(--color-accent); color: var(--color-accent); }
	}
	/* The bottom bar must cover neither the footer nor a focused control. */
	@media (max-width: 63.999rem) {
		.docs-shell { padding-bottom: calc(3.5rem + env(safe-area-inset-bottom)); }
		:global(:root:has(.docs-shell)) { scroll-padding-bottom: 4rem; }
	}
	@media (prefers-reduced-motion: no-preference) {
		:global(:root:has(.docs-shell)) { scroll-behavior: smooth; }
	}
	@media (prefers-reduced-motion: reduce) {
		.docs-header:global([data-state]) { animation: none; }
	}
	@media (prefers-reduced-transparency: reduce) {
		.docs-header:global([data-state]:not([data-state='top'])) { background: var(--color-surface-base); -webkit-backdrop-filter: none; backdrop-filter: none; }
	}
</style>
