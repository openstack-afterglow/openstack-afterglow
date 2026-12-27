<script lang="ts">
	import { onDestroy, tick, untrack } from 'svelte';
	import { Alert, Button, Tabs } from '$lib/components/ui';
	import { imageStudioApi, type ImageApiScope, type ImageGalleryItem, type ImageGalleryView } from '$lib/api/imageStudio';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { t } from '$lib/i18n/ns/chat-studio';
	import { t as commonT } from '$lib/i18n/ns/common';
	import GeneratedImagePreview from './GeneratedImagePreview.svelte';
	import { batchDelay } from '$lib/imageEffect/config';
	import { IMAGE_STUDIO_STYLES } from './imageStudioStyles';

	let { scope, canShare, revision, displayQuality }: {
		scope: ImageApiScope; canShare: boolean; revision: number; displayQuality: (value: string) => string;
	} = $props();
	const uid = $props.id();
	const tabs = $derived([
		{ value: 'shared', label: t('imageStudio.gallery.shared'), panelId: `${uid}-shared` },
		{ value: 'mine', label: t('imageStudio.gallery.mine'), panelId: `${uid}-mine` }
	]);
	let view = $state<ImageGalleryView>('shared');
	let items = $state<ImageGalleryItem[]>([]);
	let next = $state<string | null>(null);
	let loading = $state(true);
	let error = $state(false);
	let listing: AbortController | undefined;
	let mutation: AbortController | undefined;
	let selected = $state<ImageGalleryItem | null>(null);
	let sharing = $state(false);
	let shareError = $state(false);
	let dialog: HTMLDialogElement;
	let sentinel = $state<HTMLElement>();
	const dateTime = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }));
	const number = $derived(new Intl.NumberFormat(intlLocale()));
	const currency = $derived(new Intl.NumberFormat(intlLocale(), { style: 'currency', currency: 'USD', maximumFractionDigits: 8 }));

	async function load(target: ImageGalleryView, cursor: string | null) {
		listing?.abort();
		const request = new AbortController();
		listing = request;
		loading = true;
		error = false;
		try {
			const page = await imageStudioApi.gallery(target, cursor, scope, request.signal);
			if (request.signal.aborted) return;
			if (cursor === null) items = page.items;
			else {
				const known = new Set(items.map(({ run_id }) => run_id));
				items = [...items, ...page.items.filter(({ run_id }) => !known.has(run_id))];
			}
			next = page.next === cursor ? null : page.next;
		} catch {
			if (!request.signal.aborted) error = true;
		} finally {
			if (listing === request) {
				listing = undefined;
				loading = false;
			}
		}
	}
	$effect(() => {
		const target = view;
		void revision;
		untrack(() => {
			items = [];
			next = null;
			void load(target, null);
		});
	});
	$effect(() => {
		const cursor = next;
		const node = sentinel;
		const target = view;
		if (!node || cursor === null || loading || error || typeof IntersectionObserver === 'undefined') return;
		const observer = new IntersectionObserver((entries) => {
			if (entries.some((entry) => entry.isIntersecting) && !loading && !error && next === cursor && view === target) void load(target, cursor);
		}, { rootMargin: '200px' });
		observer.observe(node);
		return () => observer.disconnect();
	});

	async function inspect(item: ImageGalleryItem) {
		selected = item;
		shareError = false;
		await tick();
		if (dialog?.isConnected && !dialog.open) dialog.showModal();
	}

	async function setShared(item: ImageGalleryItem, shared: boolean) {
		if (!canShare || !item.is_mine || sharing) return;
		const request = new AbortController();
		mutation = request;
		sharing = true;
		shareError = false;
		try {
			const saved = await imageStudioApi.share(item.run_id, shared, scope, request.signal);
			if (request.signal.aborted) return;
			if (selected?.run_id === saved.run_id) selected = saved;
			// Invalidate in-flight cursor reads so an old page cannot restore an unshared row.
			if (view === 'shared' && !saved.shared) items = items.filter(({ run_id }) => run_id !== saved.run_id);
			else items = items.map((entry) => entry.run_id === saved.run_id ? saved : entry);
			void load(view, null);
		} catch {
			if (!request.signal.aborted) shareError = true;
		} finally {
			if (mutation === request) { mutation = undefined; sharing = false; }
		}
	}
	onDestroy(() => { listing?.abort(); mutation?.abort(); });

	const modelName = (item: ImageGalleryItem) => item.model.display_name || item.model.name;
	function displayDate(value: string) {
		const date = new Date(value);
		return Number.isFinite(date.getTime()) ? dateTime.format(date) : value;
	}
	function displayStyle(value: string) {
		return IMAGE_STUDIO_STYLES.find(({ id }) => id === value)?.labelKey;
	}
</script>

<section class="gallery-section" aria-labelledby={`${uid}-title`}>
	<div class="gallery-heading">
		<h2 id={`${uid}-title`}>{t('imageStudio.gallery.title')}</h2>
		<Tabs id={uid} class="gallery-tabs" items={tabs} value={view} ariaLabel={t('imageStudio.gallery.title')} onchange={(value) => { if (value === 'shared' || value === 'mine') view = value; }} />
	</div>
	{#each tabs as tab (tab.value)}
		<div role="tabpanel" id={tab.panelId} aria-labelledby={`${uid}-${tab.value}`} tabindex="0" hidden={tab.value !== view}>
			{#if tab.value === view}
				{#if loading && !items.length}
					<p class="sr-only" role="status">{t('imageStudio.gallery.loading')}</p>
					<div class="gallery-grid" aria-hidden="true">{#each [1, 2, 3, 4] as _}<div class="gallery-skeleton"></div>{/each}</div>
				{:else if !items.length && !error}
					<p class="empty">{view === 'mine' ? t('imageStudio.gallery.emptyMine') : t('imageStudio.gallery.emptyShared')}</p>
				{/if}
				{#if items.length}
					<div class="gallery-grid">
						{#each items as item, index (item.run_id)}
							{@const asset = item.images[0]}
							<button type="button" class="gallery-card" onclick={() => inspect(item)}>
								{#if asset}
									{#key asset.asset_id}<GeneratedImagePreview {asset} {scope} runId={item.run_id} alt="" delay={batchDelay(index)} />{/key}
								{/if}
								<span class="card-body">
									<span class="byline"><strong>{item.owner_name || t('imageStudio.gallery.unknownOwner')}</strong><time datetime={item.created_at}>{displayDate(item.created_at)}</time></span>
									<span class="card-prompt">{item.prompt}</span>
									<span class="card-facts"><span>{modelName(item)}</span><span class="chip">{item.options.size === 'auto' ? t('imageStudio.autoSize') : item.options.size.replace('x', ' × ')}</span></span>
									{#if view === 'mine'}<span class="byline"><span>{item.shared ? t('imageStudio.gallery.sharedStatus') : t('imageStudio.gallery.privateStatus')}</span><span>{t('imageStudio.gallery.tokens', { count: number.format(item.usage.total_tokens) })} · {item.usage.cost_usd === null ? t('imageStudio.gallery.unknownCost') : currency.format(Number(item.usage.cost_usd))}</span></span>{/if}
								</span>
							</button>
						{/each}
					</div>
				{/if}
				{#if error}<Alert tone="danger" title={t('imageStudio.gallery.loadFailed')}><Button variant="subtle" onclick={() => load(view, next)}>{t('imageStudio.retry')}</Button></Alert>{/if}
				{#if next !== null && !error}
					<div class="more" bind:this={sentinel}><Button variant="secondary" disabled={loading} onclick={() => load(view, next)}>{loading ? t('imageStudio.gallery.loading') : t('imageStudio.gallery.loadMore')}</Button></div>
				{/if}
			{/if}
		</div>
	{/each}
</section>

<dialog bind:this={dialog} aria-labelledby={`${uid}-details`} onclose={() => { selected = null; }}>
	{#if selected}
		{@const item = selected}
		{@const styleKey = item.options.style ? displayStyle(item.options.style) : undefined}
		<header class="detail-heading">
			<h2 id={`${uid}-details`}>{t('imageStudio.gallery.details')}</h2>
			<form method="dialog"><Button type="submit" size="sm" variant="ghost">{commonT('dialog.close')}</Button></form>
		</header>
		<p class="byline"><strong>{item.owner_name || t('imageStudio.gallery.unknownOwner')}</strong><time datetime={item.created_at}>{displayDate(item.created_at)}</time></p>
		{#each item.images as asset, index (asset.asset_id)}
			<GeneratedImagePreview {asset} {scope} runId={item.run_id} alt={t('imageStudio.generatedImage')} detail delay={batchDelay(index)} />
		{/each}
		<h3>{t('imageStudio.prompt')}</h3>
		<p class="full-prompt">{item.prompt}</p>
		<dl>
			<div><dt>{t('imageStudio.model')}</dt><dd>{modelName(item)}</dd></div>
			<div><dt>{t('imageStudio.size')}</dt><dd>{item.options.size === 'auto' ? t('imageStudio.autoSize') : item.options.size.replace('x', ' × ')}</dd></div>
			<div><dt>{t('imageStudio.qualityLabel')}</dt><dd>{displayQuality(item.options.quality)}</dd></div>
			<div><dt>{t('imageStudio.imageCount')}</dt><dd>{number.format(item.options.n)}</dd></div>
			{#if item.options.style}<div><dt>{t('imageStudio.styles')}</dt><dd>{styleKey ? t(styleKey) : item.options.style}</dd></div>{/if}
			{#if item.options.background}<div><dt>{t('imageStudio.options.background')}</dt><dd>{item.options.background === 'transparent' ? t('imageStudio.options.transparent') : item.options.background === 'opaque' ? t('imageStudio.options.opaque') : displayQuality(item.options.background)}</dd></div>{/if}
			{#if item.options.output_format}<div><dt>{t('imageStudio.options.format')}</dt><dd>{item.options.output_format.toUpperCase()}</dd></div>{/if}
			{#if item.options.complexity}<div><dt>{t('imageStudio.options.complexity')}</dt><dd>{displayQuality(item.options.complexity)}</dd></div>{/if}
			{#if item.options.moderation}<div><dt>{t('imageStudio.advanced.moderation')}</dt><dd>{displayQuality(item.options.moderation)}</dd></div>{/if}
			<div><dt>{t('imageStudio.gallery.usage')}</dt><dd>{t('imageStudio.gallery.tokenBreakdown', { input: number.format(item.usage.input_tokens), output: number.format(item.usage.output_tokens), total: number.format(item.usage.total_tokens) })}</dd></div>
			<div><dt>{t('imageStudio.gallery.cost')}</dt><dd>{item.usage.cost_usd === null ? t('imageStudio.gallery.unknownCost') : currency.format(Number(item.usage.cost_usd))}</dd></div>
		</dl>
		{#if item.is_mine && canShare}
			<label class="share"><input type="checkbox" checked={item.shared} disabled={sharing} onchange={(event) => { const input = event.currentTarget; const checked = input.checked; input.checked = item.shared; void setShared(item, checked); }} />{t('imageStudio.gallery.share')}</label>
			<p class="byline">{t('imageStudio.gallery.shareHelp')}</p>
			{#if shareError}<Alert tone="danger">{t('imageStudio.gallery.shareFailed')}</Alert>{/if}
		{/if}
	{/if}
</dialog>

<style>
	.gallery-section { display: grid; gap: .75rem; min-width: 0; border-top: 1px solid var(--color-line); padding-top: 1rem; }
	.gallery-heading, .detail-heading { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: .5rem 1rem; }
	.gallery-heading :global(.gallery-tabs) { overflow: visible; flex-wrap: wrap; }
	h2 { margin: 0; color: var(--color-ink-0); font-size: 1.125rem; font-weight: 650; }
	h3 { margin: .75rem 0 .25rem; color: var(--color-ink-0); font-size: .875rem; font-weight: 650; }
	.gallery-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 14rem), 1fr)); gap: .75rem; }
	.gallery-card { min-width: 0; display: grid; align-content: start; padding: 0; overflow: hidden; text-align: start; border: 1px solid var(--color-line); border-radius: var(--radius-lg); background: var(--color-surface-raised); color: var(--color-ink-0); cursor: pointer; }
	.gallery-card:hover { border-color: var(--color-line-2); }
	.gallery-card:focus-visible, [role='tabpanel']:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.card-body { display: grid; min-width: 0; gap: .5rem; padding: .75rem; }
	.byline, .card-facts { display: flex; flex-wrap: wrap; align-items: baseline; gap: .15rem .5rem; overflow-wrap: anywhere; }
	.byline, .card-facts, .share, .empty { font-size: .8125rem; color: var(--color-ink-2); }
	.byline strong { color: var(--color-ink-1); }
	.card-prompt { display: -webkit-box; overflow: hidden; overflow-wrap: anywhere; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; font-size: .875rem; line-height: 1.4; }
	.chip { border: 1px solid var(--color-line); padding: .125rem .375rem; border-radius: var(--radius-sm); font-variant-numeric: tabular-nums; }
	.gallery-skeleton { aspect-ratio: 1; background: var(--color-surface-sunken); border: 1px solid var(--color-line); border-radius: var(--radius-lg); }
	.empty { padding-block: 1.5rem; }
	.more { display: flex; justify-content: center; margin-top: .75rem; }
	dialog { width: min(42rem, calc(100% - 2rem)); max-height: calc(100dvh - 2rem); margin: auto; padding: 1rem; overflow: auto; color: var(--color-ink-0); background: var(--color-surface-raised); border: 1px solid var(--color-line); border-radius: var(--radius-xl); box-shadow: var(--shadow-popover); }
	dialog:modal { overscroll-behavior: contain; }
	dialog::backdrop { background: var(--color-surface-scrim); overflow: hidden; overscroll-behavior: contain; }
	.full-prompt { white-space: pre-wrap; overflow-wrap: anywhere; font-size: .875rem; }
	dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 10rem), 1fr)); gap: .625rem; padding-block: .75rem; font-size: .8125rem; border-block: 1px solid var(--color-line); }
	dt { color: var(--color-ink-2); }
	dd { margin: 0; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
	.share { display: flex; align-items: center; min-height: 2.75rem; gap: .5rem; color: var(--color-ink-0); }
	.share input { accent-color: var(--color-action-warm); }
</style>
