<script lang="ts">
	import { untrack } from 'svelte';
	import { Button } from '$lib/components/ui';
	import { imageStudioApi, type ImageApiScope, type ImageGalleryAsset } from '$lib/api/imageStudio';
	import { t } from '$lib/i18n/ns/chat-studio';
	import { imageAssetExtension } from './imageStudioOptions';

	let { asset, runId, scope, alt, detail = false }: {
		asset: Pick<ImageGalleryAsset, 'asset_id' | 'mime_type'>; runId?: string; scope: ImageApiScope; alt: string; detail?: boolean;
	} = $props();
	let visible = $state(false);
	let url = $state('');
	let failed = $state(false);
	let attempt = $state(0);
	const extension = $derived(imageAssetExtension(asset.mime_type));

	function nearViewport(node: HTMLElement) {
		if (detail || typeof IntersectionObserver === 'undefined') {
			visible = true;
			return;
		}
		const observer = new IntersectionObserver((entries) => {
			if (!entries.some((entry) => entry.isIntersecting)) return;
			visible = true;
			observer.disconnect();
		}, { rootMargin: '160px' });
		observer.observe(node);
		return { destroy: () => observer.disconnect() };
	}

	$effect(() => {
		if (!visible || !extension) return;
		// A token refresh must not reload every visible image. The transport owns token replay.
		const requestScope = untrack(() => scope);
		const id = asset.asset_id;
		const mime = asset.mime_type;
		void attempt;
		const controller = new AbortController();
		let objectUrl = '';
		failed = false;
		const download = runId ? imageStudioApi.galleryAsset(runId, id, requestScope, controller.signal) : imageStudioApi.download(id, requestScope, controller.signal);
		download.then((blob) => {
			if (blob.type !== mime) { failed = true; return; }
			url = objectUrl = URL.createObjectURL(blob);
		}, () => { if (!controller.signal.aborted) failed = true; });
		return () => {
			controller.abort();
			if (objectUrl) URL.revokeObjectURL(objectUrl);
			url = '';
		};
	});

</script>

<div class="frame" class:detail use:nearViewport>
	{#if url && !failed}
		<img src={url} {alt} decoding="async" onerror={() => { failed = true; }} />
	{:else if failed || !extension}
		<span class="unavailable" role="status">{t('imageStudio.gallery.imageUnavailable')}</span>
	{:else if detail}
		<span role="status">{t('imageStudio.loadingImage')}</span>
	{/if}
</div>
{#if detail}
	{#if url && !failed}
		<a class="download" href={url} download={`image-${asset.asset_id}.${extension}`}>{t('imageStudio.download')}</a>
	{:else if failed}
		<Button variant="secondary" size="sm" onclick={() => { attempt += 1; }}>{t('imageStudio.retry')}</Button>
	{/if}
{/if}

<style>
	.frame { display: grid; place-items: center; aspect-ratio: 4 / 3; overflow: hidden; background: var(--color-surface-sunken); color: var(--color-ink-2); font-size: .8125rem; }
	.frame img { display: block; width: 100%; height: 100%; object-fit: cover; }
	.frame.detail { aspect-ratio: auto; min-height: 8rem; border-radius: var(--radius-md); }
	.detail img { height: auto; max-height: 55dvh; object-fit: contain; }
	.unavailable { padding: .5rem; text-align: center; }
	.download { display: inline-flex; align-items: center; min-height: 2.75rem; color: var(--color-ink-1); text-decoration: underline; text-underline-offset: .2em; }
</style>
