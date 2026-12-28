<script lang="ts">
	import { untrack } from 'svelte';
	import type { ImageCache, ImageLoader, ImageTypes } from './imageCache';
	import { rememberImageRatio, scrollRoot } from './galleryLayout';

	let { cache, cacheKey, load, mime, alt = '', assetId = '', eager = false, fit = 'cover', onerror, onload, onsize }: {
		cache: ImageCache; cacheKey: string; load: ImageLoader; mime: ImageTypes; alt?: string; assetId?: string;
		/** Load at once instead of waiting for the viewport. */
		eager?: boolean;
		fit?: 'cover' | 'contain';
		onerror?: (cause?: unknown) => void;
		onload?: (url: string) => void;
		onsize?: (width: number, height: number) => void;
	} = $props();

	let near = $state(false);
	let url = $state('');
	/* A cached image appears without a fade, so a tab switch does not flash. */
	const cached = untrack(() => Boolean(cache.peek(cacheKey)));

	function watch(node: HTMLElement) {
		if (eager || cached || typeof IntersectionObserver === 'undefined') {
			near = true;
			return;
		}
		const observer = new IntersectionObserver((entries) => {
			near = entries.some((entry) => entry.isIntersecting);
		}, { root: scrollRoot(node), rootMargin: '400px' });
		observer.observe(node);
		return { destroy: () => observer.disconnect() };
	}

	/* Once shown, the subscription is kept while mounted so the URL cannot be evicted under the image. */
	const wanted = $derived(near || Boolean(url));
	$effect(() => {
		if (!wanted) return;
		const key = cacheKey;
		/* A credential refresh changes the loader, not the image. */
		const [loader, type] = untrack(() => [load, mime] as const);
		const unsubscribe = cache.subscribe(key, type, loader, (state) => {
			// A cached image answers inside this effect: callbacks must not become its dependencies.
			untrack(() => {
				if ('url' in state) {
					url = state.url;
					onload?.(state.url);
				} else onerror?.(state.error);
			});
		});
		return () => {
			unsubscribe();
			url = '';
		};
	});
</script>

<span class="lazy" use:watch>
	{#if url}
		<img src={url} {alt} decoding="async" class:fade={!cached} style:object-fit={fit}
			onload={(event) => { const image = event.currentTarget as HTMLImageElement; rememberImageRatio(assetId, image.naturalWidth, image.naturalHeight); if (image.naturalWidth && image.naturalHeight) onsize?.(image.naturalWidth, image.naturalHeight); }}
			onerror={() => onerror?.()} />
	{/if}
</span>

<style>
	/* The placeholder is the plain surface: finished images need no waiting animation. */
	.lazy { position: absolute; inset: 0; display: block; background: var(--color-surface-sunken); }
	img { display: block; width: 100%; height: 100%; }
	@media (prefers-reduced-motion: no-preference) {
		img.fade { animation: lazy-fade .18s ease-out both; }
	}
	@keyframes lazy-fade { from { opacity: 0; } }
</style>
