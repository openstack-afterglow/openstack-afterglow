<script lang="ts">
	import { untrack } from 'svelte';
	import { Button } from '$lib/components/ui';
	import { imageStudioApi, type ImageApiScope, type ImageGalleryAsset } from '$lib/api/imageStudio';
	import { t } from '$lib/i18n/ns/chat-studio';
	import { imageAssetExtension } from './imageStudioOptions';
	import ImageEffectBox from './ImageEffectBox.svelte';
	import { ApiError } from '$lib/api/client';

	let { asset, runId, scope, alt, detail = false, live = false, delay = 0 }: {
		asset: Pick<ImageGalleryAsset, 'asset_id' | 'mime_type'> & { width?: number | null; height?: number | null };
		runId?: string; scope: ImageApiScope; alt: string; detail?: boolean;
		/** Generated just now in this view: the dots are already showing. */
		live?: boolean;
		/** Arrival delay within a batch, ms. */
		delay?: number;
	} = $props();
	let reason = $state<string | undefined>();
	const ratio = $derived(!detail ? 4 / 3 : asset.width && asset.height ? asset.width / asset.height : 1);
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
		reason = undefined;
		const download = runId ? imageStudioApi.galleryAsset(runId, id, requestScope, controller.signal) : imageStudioApi.download(id, requestScope, controller.signal);
		download.then((blob) => {
			if (blob.type !== mime) { failed = true; return; }
			url = objectUrl = URL.createObjectURL(blob);
		}, (cause) => {
			if (controller.signal.aborted) return;
			reason = cause instanceof ApiError ? t('imageStudio.requestFailed', { status: cause.status }) : t('imageStudio.connectionFailed');
			failed = true;
		});
		return () => {
			controller.abort();
			if (objectUrl) URL.revokeObjectURL(objectUrl);
			url = '';
		};
	});

</script>

<div class="frame" class:detail use:nearViewport>
	{#if visible || failed || !extension}
		{#key attempt}
			<ImageEffectBox src={url} {alt} {ratio} {delay} {live} generating={live} showStatus={detail}
				fit={detail ? 'contain' : 'cover'} maxHeight={detail ? '55dvh' : undefined} assetKey={asset.asset_id}
				failure={failed || !extension ? { title: t('imageStudio.gallery.imageUnavailable'), detail: reason } : null}
				onerror={() => { failed = true; }} />
		{/key}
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
	.frame { display: grid; min-width: 0; color: var(--color-ink-2); font-size: .8125rem; }
	.frame:not(.detail) { aspect-ratio: 4 / 3; overflow: hidden; background: var(--color-surface-canvas); }
	.frame.detail { min-height: 8rem; align-content: center; }
	.download { display: inline-flex; align-items: center; min-height: 2.75rem; color: var(--color-ink-1); text-decoration: underline; text-underline-offset: .2em; }
</style>
