<script lang="ts">
	import { onMount, setContext, tick } from 'svelte';
	import type { Snippet } from 'svelte';
	import { afterNavigate } from '$app/navigation';
	import { page } from '$app/stores';
	import type { DocsLocale } from '$lib/docs/locales';
	import { readingOutlineKey, type ReadingLink, type ReadingGroup, type OutlineItem } from '$lib/docs/reading';
	import Button from '$lib/components/ui/Button.svelte';
	import { siteConfig } from '$lib/config/site';
	import { resolveLandingLogoPath } from '$lib/config/brandAssets';
	import { auth, isLoggedIn } from '$lib/stores/auth';
	import { resolvedTheme } from '$lib/stores/theme';
	import { docsLanguageHref, docsMessages } from '$lib/docs/locales';
	import LocaleSelect from '$lib/i18n/LocaleSelect.svelte';
	import ThemeSelect from '$lib/components/ThemeSelect.svelte';


	let { children, locale, title, home, alternate, groups, outline = [], localeOptions, closeLabel = '×', publicNote = true }: {
		children: Snippet; locale: DocsLocale; title: string; home: ReadingLink; alternate: ReadingLink;
		groups: ReadingGroup[]; outline?: OutlineItem[]; localeOptions?: readonly DocsLocale[]; closeLabel?: string; publicNote?: boolean;
	} = $props();
	const messages = $derived(docsMessages[locale]);
	const consoleLabel = $derived($isLoggedIn ? messages.consoleReturn : messages.consoleAccess);
	const consoleHref = $derived($page.data.mockup?.active ? $page.data.mockup.homePath : ($isLoggedIn ? ($auth.projectId ? '/dashboard' : '/select-project') : '/login'));
	let themeReady = $state(false);
	const logoPath = $derived(resolveLandingLogoPath($siteConfig, themeReady ? $resolvedTheme : 'dark'));
	let languageOpen = $state(false);
	let floating = $state(false);
	let leaving = $state(false);
	let activeId = $state('');
	let moreAbove = $state(false);
	let moreBelow = $state(false);
	setContext(readingOutlineKey, { get activeId() { return activeId; } });
	let sidebar: HTMLElement;
	let headerSpace: HTMLElement;
	let main: HTMLElement;
	let dialog: HTMLDialogElement;
	let sheet = $state<'pages' | 'outline'>('pages');
	let frame = 0;
	let exitTimer: ReturnType<typeof setTimeout> | undefined;
	const scrollKey = $derived(`reading-sidebar:${home.href.split('?')[0]}`);

	function measure() {
		frame = 0;
		const opening = main?.querySelector('[data-reading-opening]') ?? headerSpace;
		const float = !!opening && opening.getBoundingClientRect().bottom <= 0;
		if (float) {
			clearTimeout(exitTimer);
			floating = true;
			leaving = false;
		} else if (floating && !leaving) {
			if (matchMedia('(prefers-reduced-motion: reduce)').matches) floating = false;
			else {
				leaving = true;
				exitTimer = setTimeout(() => { floating = false; leaving = false; }, 120);
			}
		}
		const line = innerHeight * 0.2;
		let current = '';
		for (const item of outline) {
			const heading = document.getElementById(`${item.id}-title`);
			if (heading && heading.getBoundingClientRect().top <= line) current = item.id;
		}
		activeId = current;
	}
	function schedule() { if (!frame) frame = requestAnimationFrame(measure); }
	function sidebarScroll() {
		if (!sidebar?.clientHeight) return;
		moreAbove = sidebar.scrollTop > 1;
		moreBelow = sidebar.scrollHeight - sidebar.scrollTop - sidebar.clientHeight > 1;
		try { sessionStorage.setItem(scrollKey, String(sidebar.scrollTop)); } catch { /* storage is optional */ }
	}
	function openSheet(kind: typeof sheet) {
		sheet = kind;
		dialog.showModal();
		dialog.querySelector<HTMLButtonElement>('.sheet-heading button')?.focus();
	}
	function clickSheet(event: MouseEvent) {
		const target = event.target;
		if (target instanceof Element && target.closest('a[href]')) dialog.close();
		else if (target === dialog) {
			const { left, right, top, bottom } = dialog.getBoundingClientRect();
			if (event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom) dialog.close();
		}
	}
	function onKeydown(event: KeyboardEvent) {
		if (event.key !== '/' || event.altKey || event.ctrlKey || event.metaKey || dialog?.open ||
			(event.target instanceof Element && event.target.closest('input, textarea, select, [contenteditable], [role="textbox"]'))) return;
		const search = document.getElementById('docs-search');
		if (search) { event.preventDefault(); search.focus(); }
	}
	onMount(() => {
		themeReady = true;
		const observer = new ResizeObserver(() => { sidebarScroll(); schedule(); });
		observer.observe(main);
		observer.observe(sidebar);
		return () => { observer.disconnect(); cancelAnimationFrame(frame); clearTimeout(exitTimer); };
	});
	afterNavigate(async () => {
		dialog?.close();
		languageOpen = false;
		await tick();
		if (sidebar?.clientHeight) {
			try { sidebar.scrollTop = Number(sessionStorage.getItem(scrollKey) ?? 0); } catch { /* storage is optional */ }
			const selected = sidebar.querySelector<HTMLElement>('[aria-current="page"]');
			if (selected) {
				const item = selected.getBoundingClientRect();
				const viewport = sidebar.getBoundingClientRect();
				if (item.top < viewport.top) sidebar.scrollTop -= viewport.top - item.top;
				else if (item.bottom > viewport.bottom) sidebar.scrollTop += item.bottom - viewport.bottom;
			}
			sidebarScroll();
		}
		schedule();
	});
</script>

<svelte:window onscroll={schedule} onresize={schedule} onkeydown={onKeydown} />

{#snippet navLink(link: ReadingLink)}
	<a href={link.href} aria-current={link.current ? 'page' : undefined} class:current={link.current}>{link.label}</a>
{/snippet}
{#snippet navigation()}
	<nav aria-label={messages.navigation} class="docs-navigation">
		{@render navLink(home)}
		{#each groups as group (group.label)}
			<div class="nav-group"><p>{group.label}</p>{#each group.links as link (link.href)}{@render navLink(link)}{/each}</div>
		{/each}
		<div class="nav-group">{@render navLink(alternate)}</div>
	</nav>
{/snippet}

<div class="docs-shell" lang={locale}>
	<a href="#main-content" class="docs-skip" onclick={() => main?.focus()}>{messages.skip}</a>
	<div class="header-space" bind:this={headerSpace}>
	<header class="docs-header" class:floating class:leaving>
		<div class="header-inner">
			<a class="docs-brand" href="/" title={messages.homeTitle}>
				<img src={logoPath} alt="" width="28" height="28" />
				<span>{$siteConfig.site_name}</span>
			</a>
			<a class="docs-label" href={home.href}>{title}</a>
			<div class="header-actions">
				<a class="home-link" href="/">{messages.home}</a>
				<LocaleSelect id="docs-locale" variant="labelled" {locale} locales={localeOptions} label={messages.language} href={(language) => docsLanguageHref($page.url, language)} bind:open={languageOpen} />
				<ThemeSelect id="docs-theme" {locale} />
				<Button variant="primary" href={consoleHref} ariaLabel={consoleLabel} title={consoleLabel} class="min-h-11 min-w-11">
					<svg class="console-icon size-4" fill="none" stroke="currentColor" stroke-width="1.5" viewBox="0 0 24 24" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" d="M8 3H4v18h4M12 8l4 4-4 4M8 12h12" /></svg>
					<span class="console-label">{consoleLabel}</span>
				</Button>
			</div>
		</div>
	</header>
	</div>
	<div class="docs-frame">
		<aside class="docs-sidebar" aria-label={messages.navigation} bind:this={sidebar} onscroll={sidebarScroll} data-more-above={moreAbove} data-more-below={moreBelow}>
			{@render navigation()}
			{#if publicNote}<p class="sidebar-note">{messages.publicNote[0]}<br />{messages.publicNote[1]}</p>{/if}
		</aside>
		<main id="main-content" tabindex="-1" bind:this={main}>{@render children()}</main>
	</div>
	<footer class="docs-footer"><span>{$siteConfig.site_name} · {title}</span><a href="/">{messages.backHome} →</a></footer>
	<div class="reading-switch" class:guide-switch={!outline.length}>
		<button type="button" class="page-list-trigger" aria-haspopup="dialog" onclick={() => openSheet('pages')}>{messages.menu}</button>
		{#if outline.length}<button type="button" aria-haspopup="dialog" onclick={() => openSheet('outline')}>{messages.toc}</button>{/if}
	</div>
	<dialog class="reader-dialog" bind:this={dialog} onclick={clickSheet} aria-labelledby="reader-sheet-title">
		<div class="sheet-heading"><strong id="reader-sheet-title">{sheet === 'pages' ? messages.menu : messages.toc}</strong><button type="button" onclick={() => dialog.close()} aria-label={closeLabel}>{closeLabel}</button></div>
		{#if sheet === 'pages'}{@render navigation()}{:else}
			<nav class="sheet-outline" aria-label={messages.toc}>
				{#each outline as item (item.id)}<a href={`#${item.id}`} aria-current={activeId === item.id ? 'location' : undefined}>{item.title}</a>{/each}
			</nav>
		{/if}
	</dialog>
</div>

<style>
	.docs-shell { min-height: 100dvh; background: var(--color-surface-canvas); color: var(--color-ink-1); }
	.docs-skip { position: fixed; top: 0.75rem; left: 1rem; z-index: var(--z-command); padding: 0.75rem 1rem; border-radius: var(--radius-md); background: var(--color-surface-raised); color: var(--color-ink-0); transform: translateY(-200%); }
	.docs-skip:focus-visible { transform: translateY(0); box-shadow: var(--focus-ring); }
	.docs-header { position: absolute; inset: 0 0 auto; z-index: var(--z-header); }
	.header-inner { display: flex; width: 100%; min-height: 4rem; max-width: var(--app-content-max-width); align-items: center; gap: 0.75rem; margin-inline: auto; padding: 0.5rem 1rem; }
	.docs-brand { display: flex; min-width: 0; align-items: center; gap: 0.625rem; color: var(--color-ink-0); font-size: 0.875rem; font-weight: 600; text-decoration: none; }
	.docs-brand img { flex-shrink: 0; object-fit: contain; }
	.docs-brand span { display: none; overflow: hidden; max-width: 10rem; text-overflow: ellipsis; white-space: nowrap; }
	.docs-label { display: inline-flex; min-height: 2.75rem; align-items: center; border-left: 1px solid var(--color-line); padding-left: 0.75rem; color: var(--color-ink-0); font-size: 0.875rem; font-weight: 600; text-decoration: none; }
	.header-actions { display: flex; margin-left: auto; flex-shrink: 0; align-items: center; gap: 0.5rem; }
	.home-link { display: none; min-height: 2.75rem; align-items: center; color: var(--color-ink-2); font-size: 0.8125rem; text-decoration: none; }
	.console-label { display: none; }
	.docs-shell:is(:lang(ja), :lang(zh-CN)) :global(:is(h1, h2, h3, p, a, li)) { word-break: normal; overflow-wrap: anywhere; }
	.docs-frame { display: grid; width: 100%; max-width: var(--app-content-max-width); gap: 1.5rem; margin-inline: auto; padding: 1rem; }
	.docs-sidebar { display: none; }
	.docs-navigation { display: flex; flex-direction: column; gap: 0.25rem; font-size: 0.8125rem; }
	.docs-navigation a { display: flex; min-height: 2.75rem; align-items: center; border-radius: var(--radius-md); padding: 0.5rem 0.75rem; color: var(--color-ink-2); text-decoration: none; transition: background var(--motion-duration-fast) var(--motion-ease-standard), color var(--motion-duration-fast) var(--motion-ease-standard); }
	.docs-navigation a:hover { background: var(--color-surface-sunken); color: var(--color-ink-0); }
	.docs-navigation a.current { background: var(--color-surface-selected); color: var(--color-ink-0); font-weight: 600; }
	.nav-group { margin-top: 1.25rem; }
	.nav-group p { margin: 0 0 0.375rem; padding-inline: 0.75rem; color: var(--color-ink-1); font-size: 0.75rem; font-weight: 600; }
	.sidebar-note { margin: 1.5rem 0 0; border-top: 1px solid var(--color-line); padding: 1rem 0.75rem; color: var(--color-ink-2); font-size: 0.75rem; line-height: 1.6; }
	main { min-width: 0; scroll-margin-top: 5rem; }
	main:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.docs-footer { display: flex; flex-wrap: wrap; gap: 0.75rem 1.5rem; justify-content: space-between; align-items: center; margin-top: 4rem; border-top: 1px solid var(--color-line); padding-block: 1rem; color: var(--color-ink-2); font-size: 0.75rem; }
	.docs-footer a { display: inline-flex; min-height: 2.75rem; align-items: center; color: var(--color-ink-1); text-decoration: none; }
	a:focus-visible, button:focus-visible { outline: none; box-shadow: var(--focus-ring); border-radius: var(--radius-md); }
	@media (min-width: 40rem) { .docs-brand span, .console-label { display: block; } .console-icon { display: none; } }
	@media (min-width: 48rem) {
		.header-inner { padding-inline: 1.5rem; }
		.home-link { display: flex; }
		.docs-frame { grid-template-columns: 14rem minmax(0, 1fr); padding: 1.5rem; gap: 2rem; }
		.docs-sidebar { position: sticky; top: 5.5rem; display: block; align-self: start; max-height: calc(100dvh - 6.5rem); overflow-y: auto; overscroll-behavior: contain; scrollbar-width: none; }
	}

	.header-space { position: relative; min-height: 4rem; }
	.docs-header.floating { position: fixed; background: var(--color-surface-base); border-bottom: 1px solid var(--color-line); animation: float-in 320ms ease-out both; }
	.docs-header.leaving { animation: float-out 120ms ease-in both; pointer-events: none; }
	@keyframes float-in { from { transform: translateY(-24px); filter: blur(8px); opacity: 0; } to { transform: none; filter: none; opacity: 1; } }
	@keyframes float-out { to { transform: translateY(-24px); filter: blur(8px); opacity: 0; } }
	.docs-sidebar[data-more-above='true'] { mask-image: linear-gradient(transparent, black 1.25rem); }
	.docs-sidebar[data-more-below='true'] { mask-image: linear-gradient(black calc(100% - 1.25rem), transparent); }
	.docs-sidebar[data-more-above='true'][data-more-below='true'] { mask-image: linear-gradient(transparent, black 1.25rem, black calc(100% - 1.25rem), transparent); }
	.reading-switch { display: none; }
	.reader-dialog { inset: auto 0 0; margin: 0 auto; width: min(100%, 36rem); max-width: 100%; max-height: 75dvh; padding: 1rem 1rem max(1rem, env(safe-area-inset-bottom)); color: var(--color-ink-0); background: var(--color-surface-base); border: 1px solid var(--color-line); border-radius: var(--radius-lg) var(--radius-lg) 0 0; }
	.reader-dialog::backdrop { background: rgb(0 0 0 / 55%); }
	.sheet-heading { display: flex; justify-content: space-between; align-items: center; gap: 1rem; margin-bottom: 0.5rem; }
	.reading-switch button, .sheet-heading button { min-height: 3rem; padding-inline: 0.75rem; cursor: pointer; }
	.reader-dialog :is(.docs-navigation a, .sheet-outline a) { min-height: 3rem; }
	.sheet-outline a { display: flex; align-items: center; padding-inline: 0.75rem; }
	.sheet-outline a[aria-current='location'] { border-inline-start: 2px solid var(--color-accent); color: var(--color-accent); }
	.docs-footer { max-width: var(--app-content-max-width); margin-inline: auto; padding-inline: 1rem; }
	@media (max-width: 63.999rem) {
		.docs-shell { padding-bottom: calc(3rem + env(safe-area-inset-bottom)); }
		.reading-switch { position: fixed; z-index: var(--z-header); inset: auto 0 0; display: flex; background: var(--color-surface-base); border-top: 1px solid var(--color-line); padding-bottom: env(safe-area-inset-bottom); }
		.reading-switch button { flex: 1; font-size: 0.875rem; }
		.reading-switch button + button { border-inline-start: 1px solid var(--color-line); }
		.reading-switch:empty { display: none; }
	}
	@media (min-width: 48rem) { .page-list-trigger { display: none; } }
	@media (48rem <= width < 64rem) { .guide-switch { display: none; } }
	@media (max-width: 39.999rem) { .header-inner { gap: 0.375rem; padding-inline: 0.625rem; } .docs-label { padding-left: 0.375rem; } .header-actions { gap: 0.125rem; } }
	@media (prefers-reduced-motion: reduce) {
		.docs-shell :global(*) { scroll-behavior: auto !important; }
		.docs-header:is(.floating, .leaving) { animation: none; }
		.docs-header.leaving { visibility: hidden; }
	}
</style>
