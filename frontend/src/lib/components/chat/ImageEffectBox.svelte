<script module lang="ts">
	/** Images already shown in this page session: a remount must not replay their arrival. */
	const shownImages = new Set<string>();
</script>

<script lang="ts">
	import { onMount, untrack, type Snippet } from 'svelte';
	import { t } from '$lib/i18n/ns/chat-studio';
	import { DIRECT_THRESHOLD_MS, REFINING_AFTER_MS } from '$lib/imageEffect/config';
	import { createEffectBox, prefersReducedMotion, type EffectBox } from '$lib/imageEffect/stage';
	import ImageStatusLine from './ImageStatusLine.svelte';

	interface Props {
		src?: string;
		alt?: string;
		/** The picture is being made (draft / refining wording); otherwise it is only being loaded. */
		generating?: boolean;
		/** Replaces the waiting wording, e.g. while queued. */
		waitingText?: string;
		/** The dots were already on screen (live generation): no 300ms grace and no dot fade-in. */
		live?: boolean;
		showStatus?: boolean;
		failure?: { title: string; detail?: string } | null;
		actions?: Snippet;
		/** width / height until the image reports its own. */
		ratio?: number;
		maxHeight?: string;
		/** Thumbnails keep their crop; otherwise the box takes the image's own proportions. */
		fit?: 'contain' | 'cover';
		delay?: number;
		assetKey?: string;
		onerror?: () => void;
		/** The decoded image's own dimensions. */
		onsize?: (width: number, height: number) => void;
	}
	let {
		src = '', alt = '', generating = false, waitingText, live = false, showStatus = true, failure = null, actions,
		ratio = 1, maxHeight, fit = 'contain', delay = 0, assetKey, onerror, onsize
	}: Props = $props();

	/* Mount-time facts: a box does not turn into a different arrival while it lives. */
	const instant = untrack(() => live);
	const seen = untrack(() => Boolean(assetKey && shownImages.has(assetKey)));
	const mountedAt = performance.now();

	let phase = $state<'quiet' | 'waiting' | 'holding' | 'arriving' | 'shown'>(instant ? 'waiting' : 'quiet');
	let direct = $state(false);
	let animated = $state(false);
	let refining = $state(instant);
	let natural = $state(0);
	let handle: EffectBox | null = null;

	const shape = $derived(fit === 'cover' ? ratio : natural || ratio);
	const statusText = $derived(
		phase === 'arriving' || phase === 'shown' ? (generating && animated ? t('imageEffect.done') : '')
			: waitingText ?? (generating ? t(refining ? 'imageEffect.refining' : 'imageEffect.draft') : t('imageStudio.loadingImage'))
	);

	onMount(() => {
		const grace = setTimeout(() => { if (phase === 'quiet') phase = 'waiting'; }, DIRECT_THRESHOLD_MS);
		const refine = setTimeout(() => { refining = true; }, REFINING_AFTER_MS);
		return () => { clearTimeout(grace); clearTimeout(refine); };
	});

	$effect(() => {
		if (failure) {
			if (phase === 'quiet') phase = 'waiting';
			handle?.freeze();
		} else handle?.resume();
	});

	function stageCanvas(canvas: HTMLCanvasElement) {
		handle = createEffectBox(canvas.parentElement!, canvas, { instant, cover: untrack(() => fit) === 'cover' });
		if (untrack(() => failure)) handle?.freeze();
		return { destroy: () => { handle?.destroy(); handle = null; } };
	}

	function arrive(image: HTMLImageElement) {
		let cancelled = false;
		/* The arrival starts only once decoded, never on the response alone. */
		const decoded = typeof image.decode === 'function' ? image.decode() : Promise.resolve();
		void decoded.then(() => {
			if (cancelled) return;
			if (image.naturalWidth && image.naturalHeight) {
				natural = image.naturalWidth / image.naturalHeight;
				onsize?.(image.naturalWidth, image.naturalHeight);
			}
			const ready = performance.now() - mountedAt < DIRECT_THRESHOLD_MS && !instant;
			const known = assetKey;
			if (known) shownImages.add(known);
			if (ready || seen || prefersReducedMotion() || !handle) {
				direct = true;
				phase = 'shown';
				return;
			}
			phase = 'holding';
			refining = true;
			handle.reveal({
				delay, image,
				onStart: () => { animated = true; phase = 'arriving'; },
				onDone: () => { phase = 'shown'; }
			});
		}, () => { if (!cancelled) onerror?.(); });
		return { destroy: () => { cancelled = true; } };
	}
</script>

<div class="image-effect" class:cover={fit === 'cover'} data-effect-phase={failure ? 'failed' : phase} data-effect-live={live}>
	{#if showStatus && !failure && !generating && phase === 'quiet'}
		<span class="sr-only" role="status">{statusText}</span>
	{/if}
	{#if showStatus && !failure && statusText && (generating || phase !== 'quiet')}
		<ImageStatusLine text={statusText} active={phase === 'waiting' || phase === 'holding'} />
	{/if}
	<div class="stage" style:aspect-ratio={shape} style:max-width={maxHeight && fit === 'contain' ? `calc(${maxHeight} * ${shape})` : undefined}>
		{#if phase !== 'quiet' && phase !== 'shown'}
			<canvas aria-hidden="true" use:stageCanvas></canvas>
		{/if}
		{#if src && !failure}
			{#key src}
				<img {src} {alt} decoding="async" class:pending={phase !== 'shown'} class:direct style:object-fit={fit} use:arrive {onerror} />
			{/key}
		{/if}
	</div>
	{#if failure}
		<div class="failure" role="alert">
			<strong>{failure.title}</strong>
			{#if failure.detail}<span>{failure.detail}</span>{/if}
			{@render actions?.()}
		</div>
	{/if}
</div>

<style>
	.image-effect { width: 100%; min-width: 0; }
	/* `--fx-bg` and `--fx-ink` are the theme of the dots. */
	.stage { --fx-bg: var(--color-surface-canvas); --fx-ink: var(--color-ink-0); position: relative; width: 100%; margin-inline: auto; overflow: hidden; border-radius: 14px; background: var(--fx-bg); color: var(--fx-ink); isolation: isolate; transition: background-color .48s, color .48s; }
	.cover .stage { border-radius: 0; }
	canvas, img { position: absolute; inset: 0; display: block; width: 100%; height: 100%; }
	img.pending { opacity: 0; }
	img.direct { animation: image-fade .2s ease-out both; }
	@keyframes image-fade { from { opacity: 0; } }
	/* The fade is the reduced-motion arrival, so it keeps its 200ms under the global motion reset. */
	@media (prefers-reduced-motion: reduce) { .image-effect img.direct { animation-duration: .2s !important; } }
	.failure { display: grid; justify-items: center; gap: .375rem; padding: .5rem; color: var(--color-state-danger-text); font-size: var(--type-support); text-align: center; overflow-wrap: anywhere; }
	.failure span { color: var(--color-ink-1); }
</style>
