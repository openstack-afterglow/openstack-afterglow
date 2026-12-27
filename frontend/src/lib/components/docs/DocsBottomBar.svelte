<script lang="ts">
	import { tick, type Snippet } from 'svelte';
	import { afterNavigate } from '$app/navigation';
	import { docsMessages, type DocsLocale } from '$lib/docs/locales';
	import type { DocsOutlineItem } from '$lib/docs/structure';

	let { locale, pages, outline, current }: {
		locale: DocsLocale;
		pages: Snippet;
		outline: DocsOutlineItem[];
		current: string | undefined;
	} = $props();
	const messages = $derived(docsMessages[locale]);
	const currentTitle = $derived(outline.find(({ id }) => id === current)?.title ?? messages.toc);
	let pageSheet = $state<HTMLDialogElement>();
	let outlineSheet = $state<HTMLDialogElement>();
	/** Only headings that are on the page (a search can hide a category). */
	let sheetOutline = $state<DocsOutlineItem[]>([]);

	async function open(sheet: HTMLDialogElement | undefined) {
		if (!sheet) return;
		sheetOutline = outline.filter(({ id }) => document.getElementById(id));
		await tick();
		sheet.showModal();
		sheet.querySelector('[aria-current]')?.scrollIntoView({ block: 'center' });
	}
	function closeAll() {
		pageSheet?.close();
		outlineSheet?.close();
	}
	/** An entry, the close button or a press outside the sheet (on the dialog itself) closes it. */
	function dismiss(event: MouseEvent & { currentTarget: HTMLDialogElement }) {
		const target = event.target as Element;
		if (target === event.currentTarget || target.closest('a, [data-sheet-close]')) event.currentTarget.close();
	}
	afterNavigate(closeAll);
	$effect(() => {
		const wide = window.matchMedia?.('(min-width: 64rem)');
		wide?.addEventListener('change', closeAll);
		return () => wide?.removeEventListener('change', closeAll);
	});
</script>

<div class="docs-bar">
	<button type="button" aria-haspopup="dialog" onclick={() => open(pageSheet)}>
		<span aria-hidden="true">☰</span><span class="bar-label">{messages.menu}</span>
	</button>
	{#if outline.length}
		<button type="button" aria-haspopup="dialog" onclick={() => open(outlineSheet)}>
			<span class="bar-label">{currentTitle}</span><span aria-hidden="true">⌃</span>
		</button>
	{/if}
</div>

<!-- Keyboard users close with Esc (native) or the close button. -->
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog class="docs-sheet" bind:this={pageSheet} aria-labelledby="docs-pages-sheet-title" onclick={dismiss}>
	<div class="sheet-heading"><h2 id="docs-pages-sheet-title">{messages.menu}</h2><button type="button" data-sheet-close aria-label={messages.close}>✕</button></div>
	<div class="sheet-body">{@render pages()}</div>
</dialog>
{#if outline.length}
	<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
	<dialog class="docs-sheet" bind:this={outlineSheet} aria-labelledby="docs-outline-sheet-title" onclick={dismiss}>
		<div class="sheet-heading"><h2 id="docs-outline-sheet-title">{messages.toc}</h2><button type="button" data-sheet-close aria-label={messages.close}>✕</button></div>
		<nav class="sheet-body sheet-outline" aria-label={messages.toc}>
			<ul>{#each sheetOutline as item (item.id)}<li><a href={`#${item.id}`} aria-current={current === item.id ? 'location' : undefined}>{item.title}</a></li>{/each}</ul>
		</nav>
	</dialog>
{/if}

<style>
	.docs-bar { position: fixed; inset: auto 0 0; z-index: var(--z-header); display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); border-top: 1px solid var(--color-line); background: var(--color-surface-base); padding-bottom: env(safe-area-inset-bottom); }
	.docs-bar button { display: flex; min-width: 0; min-height: 3.5rem; align-items: center; justify-content: center; gap: 0.5rem; padding: 0.5rem 0.75rem; color: var(--color-ink-1); font-size: 0.8125rem; font-weight: 500; cursor: pointer; }
	.docs-bar button + button { border-left: 1px solid var(--color-line); }
	.bar-label { overflow: hidden; min-width: 0; text-overflow: ellipsis; white-space: nowrap; }
	.docs-sheet { position: fixed; inset: auto 0 0; width: 100%; max-width: 40rem; max-height: min(75dvh, 40rem); margin: 0 auto; border: 1px solid var(--color-line); border-bottom: 0; border-radius: var(--radius-lg) var(--radius-lg) 0 0; padding: 0; background: var(--color-surface-base); color: var(--color-ink-1); box-shadow: 0 -8px 30px rgb(0 0 0 / 16%); }
	.docs-sheet[open] { display: flex; flex-direction: column; }
	.docs-sheet::backdrop { background: transparent; }
	.sheet-heading { display: flex; flex-shrink: 0; align-items: center; justify-content: space-between; border-bottom: 1px solid var(--color-line); padding: 0.25rem 0.5rem 0.25rem 1rem; }
	.sheet-heading h2 { margin: 0; color: var(--color-ink-0); font-size: 0.9375rem; font-weight: 600; }
	.sheet-heading button { min-width: 3rem; min-height: 3rem; cursor: pointer; color: var(--color-ink-1); }
	.sheet-body { min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 0.75rem 0.75rem calc(0.75rem + env(safe-area-inset-bottom)); }
	.sheet-outline ul { margin: 0; padding: 0; list-style: none; }
	.sheet-outline a { display: flex; min-height: 3rem; align-items: center; border-left: 2px solid var(--color-line); padding: 0.5rem 0.75rem; color: var(--color-ink-2); font-size: 0.9375rem; line-height: 1.6; text-decoration: none; }
	.sheet-outline a[aria-current='location'] { border-left-color: var(--color-accent); color: var(--color-accent); }
	.docs-sheet :global(.docs-navigation) { font-size: 0.9375rem; }
	.docs-sheet :global(.docs-navigation a) { min-height: 3rem; }
	button:focus-visible, a:focus-visible { outline: none; box-shadow: inset 0 0 0 2px var(--color-accent); }
	@media (prefers-reduced-motion: no-preference) {
		.docs-sheet[open] { animation: docs-sheet-in var(--motion-duration-panel) var(--motion-ease-out); }
	}
	@keyframes docs-sheet-in { from { opacity: 0; transform: translateY(24px); } }
	@media (min-width: 64rem) { .docs-bar { display: none; } }
</style>
