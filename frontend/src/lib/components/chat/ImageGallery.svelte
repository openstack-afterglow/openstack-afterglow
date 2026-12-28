<script module lang="ts">
	import type { ImageGalleryAsset } from '$lib/api/imageStudio';
	import type { ImageLoader, ImageTypes } from './imageCache';

	/** The picture the viewer shows; `original` is set when it is a smaller copy of the file to save. */
	export interface ViewerSource {
		key: string;
		mime: ImageTypes;
		load: ImageLoader;
		original?: ImageLoader;
	}

	/** What the detail viewer needs for one picture, whether it came from the gallery or from a run. */
	export interface ViewerTarget {
		runId: string;
		asset: Pick<ImageGalleryAsset, 'asset_id' | 'mime_type' | 'width' | 'height' | 'thumbnail_url' | 'preview_url'>;
		source?: ViewerSource;
		model?: string | null;
		prompt?: string | null;
		usageText?: string | null;
	}
</script>

<script lang="ts">
	import { onDestroy, tick, untrack, type Snippet } from 'svelte';
	import { Alert, Button, Tabs } from '$lib/components/ui';
	import { imageRendition, imageStudioApi, type ImageApiScope, type ImageGalleryItem, type ImageGalleryView } from '$lib/api/imageStudio';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { t } from '$lib/i18n/ns/chat-studio';
	import { t as commonT } from '$lib/i18n/ns/common';
	import { ApiError } from '$lib/api/client';
	import { IMAGE_STUDIO_STYLES } from './imageStudioStyles';
	import { imageAssetExtension } from './imageStudioOptions';
	import { scrollRoot, tileRatio } from './galleryLayout';
	import LazyImage from './LazyImage.svelte';
	import type { ImageCache } from './imageCache';

	let { scope, canShare, revision, displayQuality, cache, view = $bindable('shared'), mineRunIds = $bindable(null), hiddenRunIds = [], leadCount, lead, actions }: {
		scope: ImageApiScope; canShare: boolean; revision: number; displayQuality: (value: string) => string;
		cache: ImageCache;
		view?: ImageGalleryView;
		/** Run ids present in the loaded `mine` pages; null until that view has loaded. */
		mineRunIds?: string[] | null;
		/** Runs the lead tiles draw themselves. */
		hiddenRunIds?: string[];
		leadCount: (view: ImageGalleryView) => number;
		/** Current and unfinished work, drawn before the gallery rows. */
		lead?: Snippet<[ImageGalleryView, (target: ViewerTarget) => void]>;
		actions?: Snippet;
	} = $props();
	const uid = $props.id();
	const tabs = $derived([
		{ value: 'mine', label: t('imageStudio.gallery.mine'), panelId: `${uid}-mine` },
		{ value: 'shared', label: t('imageStudio.gallery.shared'), panelId: `${uid}-shared` }
	]);
	interface ViewList { items: ImageGalleryItem[]; next: string | null; loaded: boolean; loading: boolean; error: boolean }
	const emptyList = (): ViewList => ({ items: [], next: null, loaded: false, loading: false, error: false });
	// Each view keeps its pages: switching tabs never asks the server again.
	let lists = $state<Record<ImageGalleryView, ViewList>>({ shared: emptyList(), mine: emptyList() });
	const listing: Partial<Record<ImageGalleryView, AbortController>> = {};
	const list = $derived(lists[view]);
	const tiles = $derived(list.items.filter((item) => !hiddenRunIds.includes(item.run_id))
		.flatMap((item) => item.images.map((asset) => ({ item, asset }))));
	let mutation: AbortController | undefined;
	let selected = $state<(ViewerTarget & { item?: ImageGalleryItem }) | null>(null);
	let sharing = $state(false);
	let shareError = $state(false);
	let viewerUrl = $state('');
	let viewerFailure = $state<{ detail?: string } | null>(null);
	let viewerAttempt = $state(0);
	let dialog: HTMLDialogElement;
	let sentinel = $state<HTMLElement>();
	const dateTime = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }));
	const number = $derived(new Intl.NumberFormat(intlLocale()));
	const currency = $derived(new Intl.NumberFormat(intlLocale(), { style: 'currency', currency: 'USD', maximumFractionDigits: 8 }));

	async function load(target: ImageGalleryView, cursor: string | null, merge = false) {
		listing[target]?.abort();
		const request = new AbortController();
		listing[target] = request;
		lists[target].loading = true;
		lists[target].error = false;
		try {
			const page = await imageStudioApi.gallery(target, cursor, scope, request.signal);
			if (request.signal.aborted) return;
			const current = lists[target];
			const known = new Set((cursor === null ? page.items : current.items).map(({ run_id }) => run_id));
			if (cursor !== null) {
				current.items = [...current.items, ...page.items.filter(({ run_id }) => !known.has(run_id))];
				current.next = page.next === cursor ? null : page.next;
			} else {
				// A refresh keeps the older pages already on screen, and their cursor.
				const older = merge ? current.items.filter(({ run_id }) => !known.has(run_id)) : [];
				current.items = [...page.items, ...older];
				current.next = older.length ? current.next : page.next;
			}
			current.loaded = true;
		} catch {
			if (!request.signal.aborted) lists[target].error = true;
		} finally {
			if (listing[target] === request) {
				delete listing[target];
				lists[target].loading = false;
			}
		}
	}
	$effect(() => {
		const target = view;
		untrack(() => {
			if (!lists[target].loaded && !listing[target]) void load(target, null);
		});
	});
	let seenRevision = untrack(() => revision);
	$effect(() => {
		if (revision === seenRevision) return;
		seenRevision = revision;
		untrack(() => {
			for (const target of ['mine', 'shared'] as const) if (lists[target].loaded || listing[target]) void load(target, null, true);
		});
	});
	$effect(() => {
		mineRunIds = lists.mine.loaded ? lists.mine.items.map(({ run_id }) => run_id) : null;
	});
	$effect(() => {
		const cursor = list.next;
		const node = sentinel;
		const target = view;
		if (!node || cursor === null || list.loading || list.error || typeof IntersectionObserver === 'undefined') return;
		const observer = new IntersectionObserver((entries) => {
			if (entries.some((entry) => entry.isIntersecting) && !lists[target].loading && lists[target].next === cursor && view === target) void load(target, cursor);
		}, { root: scrollRoot(node), rootMargin: '600px' });
		observer.observe(node);
		return () => observer.disconnect();
	});

	async function open(target: ViewerTarget, item?: ImageGalleryItem) {
		selected = { ...target, item: item ?? [...lists.mine.items, ...lists.shared.items].find((entry) => entry.run_id === target.runId) };
		shareError = false;
		viewerUrl = '';
		resetSave();
		viewerFailure = null;
		await tick();
		if (dialog?.isConnected && !dialog.open) dialog.showModal?.();
	}
	function close() {
		if (dialog?.open) dialog.close?.();
		selected = null;
	}
	const gallerySource = (item: ImageGalleryItem, asset: ImageGalleryItem['images'][number]) => {
		const shown = imageRendition(asset, 'thumb');
		return { ...shown, load: (signal: AbortSignal) => imageStudioApi.galleryAsset(item.run_id, asset.asset_id, scope, signal, shown.variant) };
	};
	function fullSource(target: ViewerTarget): ViewerSource {
		if (target.source) return target.source;
		const shown = imageRendition(target.asset, 'preview');
		const read = (variant?: typeof shown.variant) => (signal: AbortSignal) => imageStudioApi.galleryAsset(target.runId, target.asset.asset_id, scope, signal, variant);
		return { key: shown.key, mime: shown.mime, load: read(shown.variant), original: shown.variant ? read() : undefined };
	}

	/* The viewer shows a smaller copy: saving fetches the original only when asked. */
	let saving = $state(false);
	let saveFailed = $state(false);
	let save: AbortController | null = null;
	let savedUrl = '';
	function resetSave() {
		save?.abort();
		save = null;
		saving = false;
		saveFailed = false;
	}
	function dropSaved() {
		if (savedUrl) URL.revokeObjectURL(savedUrl);
		savedUrl = '';
	}
	onDestroy(() => { resetSave(); dropSaved(); });
	async function saveOriginal(name: string, load: ImageLoader) {
		resetSave();
		const request = (save = new AbortController());
		saving = true;
		try {
			const blob = await load(request.signal);
			if (request.signal.aborted) return;
			dropSaved();
			savedUrl = URL.createObjectURL(blob);
			const link = document.createElement('a');
			link.href = savedUrl;
			link.download = name;
			link.click();
		} catch {
			if (!request.signal.aborted) saveFailed = true;
		} finally {
			if (save === request) saving = false;
		}
	}
	function viewerError(cause?: unknown) {
		viewerFailure = { detail: cause instanceof ApiError ? t('imageStudio.requestFailed', { status: cause.status }) : cause ? t('imageStudio.connectionFailed') : undefined };
	}
	let failed = $state<string[]>([]);

	async function setShared(item: ImageGalleryItem, shared: boolean) {
		if (!canShare || !item.is_mine || sharing) return;
		const request = new AbortController();
		mutation = request;
		sharing = true;
		shareError = false;
		try {
			const saved = await imageStudioApi.share(item.run_id, shared, scope, request.signal);
			if (request.signal.aborted) return;
			if (selected?.runId === saved.run_id) selected = { ...selected, item: saved };
			// Invalidate in-flight cursor reads so an old page cannot restore an unshared row.
			const other = view === 'mine' ? 'shared' : 'mine';
			listing[other]?.abort();
			delete listing[other];
			lists[other] = emptyList();
			const current = lists[view];
			if (view === 'shared' && !saved.shared) current.items = current.items.filter(({ run_id }) => run_id !== saved.run_id);
			else current.items = current.items.map((entry) => entry.run_id === saved.run_id ? saved : entry);
			void load(view, null);
		} catch {
			if (!request.signal.aborted) shareError = true;
		} finally {
			if (mutation === request) { mutation = undefined; sharing = false; }
		}
	}
	onDestroy(() => { listing.mine?.abort(); listing.shared?.abort(); mutation?.abort(); });

	const modelName = (item: ImageGalleryItem) => item.model.display_name || item.model.name;
	function displayDate(value: string) {
		const date = new Date(value);
		return Number.isFinite(date.getTime()) ? dateTime.format(date) : value;
	}
	function displayStyle(value: string) {
		return IMAGE_STUDIO_STYLES.find(({ id }) => id === value)?.labelKey;
	}
	const displaySize = (value: string) => value === 'auto' ? t('imageStudio.autoSize') : value.replace('x', ' × ');
	const cost = (item: ImageGalleryItem) => item.usage.cost_usd === null ? t('imageStudio.gallery.unknownCost') : currency.format(Number(item.usage.cost_usd));
</script>

<section class="gallery-section" aria-label={t('imageStudio.gallery.title')}>
	<header class="gallery-bar">
		<h1>{t('imageStudio.gallery.dashboardTitle')}</h1>
		<Tabs id={uid} class="gallery-tabs" items={tabs} value={view} ariaLabel={t('imageStudio.gallery.title')} onchange={(value) => { if (value === 'shared' || value === 'mine') view = value; }} />
		{#if actions}<div class="bar-actions">{@render actions()}</div>{/if}
	</header>
	{#each tabs as tab (tab.value)}
		<div role="tabpanel" id={tab.panelId} aria-labelledby={`${uid}-${tab.value}`} tabindex="0" hidden={tab.value !== view}>
			{#if tab.value === view}
				{#if list.error}<div class="notice"><Alert tone="danger" title={t('imageStudio.gallery.loadFailed')}><Button variant="subtle" onclick={() => load(view, list.loaded ? list.next : null)}>{t('imageStudio.retry')}</Button></Alert></div>{/if}
				{#if !list.loaded && !list.error}<p class="sr-only" role="status">{t('imageStudio.gallery.loading')}</p>{/if}
				<div class="grid">
					{@render lead?.(view, (target) => open(target))}
					{#each tiles as { item, asset } (asset.asset_id)}
						{@const source = gallerySource(item, asset)}
						{@const ratio = tileRatio(asset, item.options.size)}
						<button type="button" class="tile" style:--r={ratio} data-ratio={ratio.toFixed(3)} onclick={() => open({ runId: item.run_id, asset }, item)}>
							{#if failed.includes(asset.asset_id) || !imageAssetExtension(asset.mime_type)}
								<span class="tile-failure">{t('imageStudio.gallery.imageUnavailable')}</span>
							{:else}
								<LazyImage {cache} cacheKey={source.key} load={source.load} mime={source.mime} assetId={asset.asset_id} fit={asset.width && asset.height ? 'cover' : 'contain'}
									onerror={() => { failed = [...failed, asset.asset_id]; }} />
							{/if}
							<span class="caption">
								<span class="caption-prompt">{item.prompt}</span>
								<span class="caption-facts">
									<strong>{item.owner_name || t('imageStudio.gallery.unknownOwner')}</strong>
									<span>{modelName(item)}</span>
									<span>{displaySize(item.options.size)}</span>
									{#if view === 'mine'}
										<span>{item.shared ? t('imageStudio.gallery.sharedStatus') : t('imageStudio.gallery.privateStatus')}</span>
										<span>{cost(item)}</span>
									{/if}
								</span>
							</span>
						</button>
					{/each}
					{#if !list.loaded && !list.error}
						{#each [1.5, 1, 0.75, 1.33, 1, 1.78, 0.67, 1.5] as ratio, index (index)}<div class="tile skeleton" style:--r={ratio} aria-hidden="true"></div>{/each}
					{/if}
				</div>
				{#if list.loaded && !tiles.length && !leadCount(view) && !list.error}
					<div class="empty">
						<p>{view === 'mine' ? t('imageStudio.gallery.emptyMine') : t('imageStudio.gallery.emptyShared')}</p>
						<Button variant="secondary" onclick={() => { view = view === 'mine' ? 'shared' : 'mine'; }}>{view === 'mine' ? t('imageStudio.gallery.shared') : t('imageStudio.gallery.mine')}</Button>
					</div>
				{/if}
				{#if list.loaded && list.next !== null && !list.error}
					<div class="more" bind:this={sentinel}><Button variant="secondary" disabled={list.loading} onclick={() => load(view, list.next)}>{list.loading ? t('imageStudio.gallery.loading') : t('imageStudio.gallery.loadMore')}</Button></div>
				{/if}
			{/if}
		</div>
	{/each}
</section>

<dialog bind:this={dialog} class="viewer" aria-labelledby={`${uid}-details`} onclose={() => { selected = null; }}>
	{#if selected}
		{@const target = selected}
		{@const item = target.item}
		{@const source = fullSource(target)}
		{@const styleKey = item?.options.style ? displayStyle(item.options.style) : undefined}
		{@const extension = imageAssetExtension(target.asset.mime_type)}
		<div class="viewer-stage" style:--r={tileRatio(target.asset, item?.options.size)}>
			{#if viewerFailure || !extension}
				<div class="viewer-failure" role="alert">
					<strong>{t('imageStudio.gallery.imageUnavailable')}</strong>
					{#if viewerFailure?.detail}<span>{viewerFailure.detail}</span>{/if}
					<Button variant="secondary" size="sm" onclick={() => { viewerFailure = null; viewerAttempt += 1; }}>{t('imageStudio.retry')}</Button>
				</div>
			{:else}
				{#key `${source.key}:${viewerAttempt}`}
					<LazyImage {cache} cacheKey={source.key} load={source.load} mime={source.mime} assetId={target.asset.asset_id}
						alt={t('imageStudio.generatedImage')} fit="contain" eager onload={(url) => { viewerUrl = url; }} onerror={viewerError} />
				{/key}
			{/if}
		</div>
		<aside class="viewer-side">
			<header class="detail-heading">
				<h2 id={`${uid}-details`}>{t('imageStudio.gallery.details')}</h2>
				<Button size="sm" variant="ghost" onclick={close}>{commonT('actions.close')}</Button>
			</header>
			{#if item}<p class="byline"><strong>{item.owner_name || t('imageStudio.gallery.unknownOwner')}</strong><time datetime={item.created_at}>{displayDate(item.created_at)}</time></p>{/if}
			{#if viewerUrl && extension && !viewerFailure}
				{@const name = `image-${target.asset.asset_id}.${extension}`}
				{#if source.original}
					{@const original = source.original}
					<Button variant="secondary" size="sm" disabled={saving} ariaBusy={saving} onclick={() => saveOriginal(name, original)}>{t('imageStudio.download')}</Button>
					{#if saveFailed}<p class="save-error" role="alert">{t('imageStudio.connectionFailed')}</p>{/if}
				{:else}
					<a class="download" href={viewerUrl} download={name}>{t('imageStudio.download')}</a>
				{/if}
			{/if}
			{#if item && item.images.length > 1}
				<div class="siblings">
					{#each item.images as sibling, index (sibling.asset_id)}
						<Button size="sm" variant={sibling.asset_id === target.asset.asset_id ? 'accent' : 'secondary'} ariaPressed={sibling.asset_id === target.asset.asset_id}
							ariaLabel={`${t('imageStudio.generatedImage')} ${number.format(index + 1)}`} onclick={() => open({ runId: item.run_id, asset: sibling }, item)}>{number.format(index + 1)}</Button>
					{/each}
				</div>
			{/if}
			{#if item?.prompt || target.prompt}
				<h3>{t('imageStudio.prompt')}</h3>
				<p class="full-prompt">{item?.prompt ?? target.prompt}</p>
			{/if}
			{#if item}
				<dl>
					<div><dt>{t('imageStudio.model')}</dt><dd>{modelName(item)}</dd></div>
					<div><dt>{t('imageStudio.size')}</dt><dd>{displaySize(item.options.size)}</dd></div>
					<div><dt>{t('imageStudio.qualityLabel')}</dt><dd>{displayQuality(item.options.quality)}</dd></div>
					<div><dt>{t('imageStudio.imageCount')}</dt><dd>{number.format(item.options.n)}</dd></div>
					{#if item.options.style}<div><dt>{t('imageStudio.styles')}</dt><dd>{styleKey ? t(styleKey) : item.options.style}</dd></div>{/if}
					{#if item.options.background}<div><dt>{t('imageStudio.options.background')}</dt><dd>{item.options.background === 'transparent' ? t('imageStudio.options.transparent') : item.options.background === 'opaque' ? t('imageStudio.options.opaque') : displayQuality(item.options.background)}</dd></div>{/if}
					{#if item.options.output_format}<div><dt>{t('imageStudio.options.format')}</dt><dd>{item.options.output_format.toUpperCase()}</dd></div>{/if}
					{#if item.options.complexity}<div><dt>{t('imageStudio.options.complexity')}</dt><dd>{displayQuality(item.options.complexity)}</dd></div>{/if}
					{#if item.options.moderation}<div><dt>{t('imageStudio.advanced.moderation')}</dt><dd>{displayQuality(item.options.moderation)}</dd></div>{/if}
					<!-- Unit-priced models report no tokens; zeros would read as free usage. -->
					{#if item.usage.total_tokens > 0}<div><dt>{t('imageStudio.gallery.usage')}</dt><dd>{t('imageStudio.gallery.tokenBreakdown', { input: number.format(item.usage.input_tokens), output: number.format(item.usage.output_tokens), total: number.format(item.usage.total_tokens) })}</dd></div>{/if}
					<div><dt>{t('imageStudio.gallery.cost')}</dt><dd>{cost(item)}</dd></div>
				</dl>
			{:else if target.model}
				<p class="byline">{t('imageStudio.model')}: {target.model}</p>
			{/if}
			{#if target.usageText}<p class="byline">{target.usageText}</p>{/if}
			{#if item?.is_mine && canShare}
				<label class="share"><input type="checkbox" checked={item.shared} disabled={sharing} onchange={(event) => { const input = event.currentTarget; const checked = input.checked; input.checked = item.shared; void setShared(item, checked); }} />{t('imageStudio.gallery.share')}</label>
				<p class="byline">{t('imageStudio.gallery.shareHelp')}</p>
				{#if shareError}<Alert tone="danger">{t('imageStudio.gallery.shareFailed')}</Alert>{/if}
			{/if}
		</aside>
	{/if}
</dialog>

<style>
	.gallery-section { display: flex; flex: 1 0 auto; flex-direction: column; min-width: 0; }
	.gallery-bar { position: sticky; top: 0; z-index: 5; display: flex; flex-wrap: wrap; align-items: center; gap: .25rem 1rem; min-height: 3rem; padding: .25rem .75rem; background: var(--color-surface-canvas); border-bottom: 1px solid var(--color-line); }
	.gallery-bar h1 { margin: 0; font-size: 1rem; font-weight: 650; color: var(--color-ink-0); }
	.gallery-bar :global(.gallery-tabs) { overflow: visible; flex-wrap: wrap; border-bottom: 0; }
	.bar-actions { margin-inline-start: auto; }
	[role='tabpanel']:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.notice { padding: .5rem .75rem; }
	/* Justified rows: width and growth are proportional to the ratio, so a row shares one height
	   and no image is cropped. The space is reserved before any image arrives. */
	.grid { --row: clamp(9rem, 21vw, 19rem); display: flex; flex-wrap: wrap; align-items: flex-start; gap: 4px; padding: 4px; }
	.grid::after { content: ''; flex: 1000000 1 0; }
	.grid :global(.tile) { position: relative; flex: calc(var(--r) * 100) 1 calc(var(--r) * var(--row)); min-width: 0; max-width: 100%; aspect-ratio: var(--r); padding: 0; margin: 0; overflow: hidden; border: 0; border-radius: var(--radius-sm); background: var(--color-surface-sunken); color: var(--color-ink-0); text-align: start; }
	button.tile { cursor: pointer; }
	.grid :global(button.tile:focus-visible) { outline: none; box-shadow: inset 0 0 0 3px var(--color-action-warm); }
	button.tile:focus-visible::after { content: ''; position: absolute; inset: 0; box-shadow: inset 0 0 0 3px var(--color-action-warm); pointer-events: none; }
	.tile-failure { position: absolute; inset: 0; display: grid; place-content: center; padding: .5rem; text-align: center; font-size: .8125rem; color: var(--color-ink-2); }
	/* Text over arbitrary pictures: a fixed dark wash and white ink in both themes. */
	.caption { position: absolute; inset-inline: 0; bottom: 0; display: grid; gap: .25rem; padding: 2rem .625rem .5rem; background: linear-gradient(transparent, var(--color-media-scrim)); color: var(--color-media-ink); font-size: .75rem; line-height: 1.35; opacity: 0; transition: opacity var(--motion-duration-fast) var(--motion-ease-standard); }
	button.tile:hover .caption, button.tile:focus-visible .caption { opacity: 1; }
	.caption-prompt { display: -webkit-box; overflow: hidden; overflow-wrap: anywhere; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; font-size: .8125rem; }
	.caption-facts { display: flex; flex-wrap: wrap; gap: .125rem .5rem; overflow: hidden; max-height: 2.1rem; }
	.empty { display: grid; justify-items: center; align-content: center; gap: .75rem; min-height: 40vh; padding: 2rem 1rem; text-align: center; color: var(--color-ink-2); font-size: var(--type-body); }
	.empty p { margin: 0; }
	.more { display: flex; justify-content: center; padding: .75rem; }

	.viewer { width: 100vw; height: 100dvh; max-width: none; max-height: none; margin: 0; padding: 0; border: 0; color: var(--color-ink-0); background: var(--color-surface-canvas); overflow: auto; }
	.viewer[open] { display: grid; grid-template-columns: minmax(0, 1fr) minmax(18rem, 24rem); grid-template-rows: minmax(0, 1fr); }
	.viewer:modal { overscroll-behavior: contain; }
	.viewer::backdrop { background: var(--color-surface-scrim); }
	.viewer-stage { position: relative; min-width: 0; min-height: 0; }
	.viewer-stage :global(.lazy) { inset: 1rem; background: transparent; }
	.viewer-failure { position: absolute; inset: 0; display: grid; place-content: center; justify-items: center; gap: .5rem; padding: 1rem; text-align: center; color: var(--color-state-danger-text); font-size: var(--type-support); }
	.viewer-side { min-width: 0; min-height: 0; overflow: auto; overscroll-behavior: contain; padding: 1rem; border-inline-start: 1px solid var(--color-line); background: var(--color-surface-raised); }
	.detail-heading { display: flex; align-items: center; justify-content: space-between; gap: .5rem 1rem; }
	h2 { margin: 0; color: var(--color-ink-0); font-size: 1rem; font-weight: 650; }
	h3 { margin: .75rem 0 .25rem; color: var(--color-ink-0); font-size: .875rem; font-weight: 650; }
	.byline { display: flex; flex-wrap: wrap; align-items: baseline; gap: .15rem .5rem; overflow-wrap: anywhere; font-size: .8125rem; color: var(--color-ink-2); }
	.byline strong { color: var(--color-ink-1); }
	.siblings { display: flex; flex-wrap: wrap; gap: .375rem; }
	.full-prompt { white-space: pre-wrap; overflow-wrap: anywhere; font-size: .875rem; }
	dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 9rem), 1fr)); gap: .625rem; padding-block: .75rem; font-size: .8125rem; border-block: 1px solid var(--color-line); }
	dt { color: var(--color-ink-2); }
	dd { margin: 0; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
	.share { display: flex; align-items: center; min-height: 2.75rem; gap: .5rem; font-size: .8125rem; color: var(--color-ink-0); }
	.share input { accent-color: var(--color-action-warm); }
	.save-error { margin: 0; color: var(--color-state-danger); }
	.download { display: inline-flex; align-items: center; min-height: 2.75rem; color: var(--color-ink-1); text-decoration: underline; text-underline-offset: .2em; }
	@media (max-width: 767.98px) {
		/* The tabs name the page on a phone; the heading stays for assistive technology. */
		.gallery-bar h1 { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
		.grid { --row: 8.5rem; gap: 2px; padding: 2px; }
		.viewer[open] { display: block; }
		.viewer-stage { height: min(70dvh, calc(100vw / var(--r) + 2rem)); min-height: 14rem; }
		.viewer-stage :global(.lazy) { inset: .5rem; }
		.viewer-side { overflow: visible; border-inline-start: 0; border-top: 1px solid var(--color-line); }
	}
	@media (prefers-reduced-motion: reduce) { .caption { transition: none; } }
</style>
