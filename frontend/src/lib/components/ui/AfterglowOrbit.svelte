<script lang="ts">
	import { onMount } from 'svelte';
	import { REDUCED_MOTION_QUERY } from '$lib/design/tokens';
	import { afterglowGeometry, createAfterglowScene, type AfterglowBasis, type AfterglowGeometry } from './afterglowLoadingScene';

	interface Props {
		active?: boolean;
		/** A soft light follows the mouse (touch input ignored). */
		interactive?: boolean;
		/**
		 * Scale from the frame the host sets in `--afterglow-basis-width/height` instead of the canvas box, so
		 * scenes of different widths sharing that frame draw the same ring and glyphs (entry stages).
		 */
		basis?: boolean;
		/**
		 * Read time from the page clock (minus this instance's own pauses), so a scene that replaces another
		 * one mid-transition shows the same moment instead of restarting.
		 */
		sharedClock?: boolean;
		ongeometry?: (geometry: AfterglowGeometry) => void;
	}

	let { active = true, interactive = false, basis = false, sharedClock = false, ongeometry }: Props = $props();
	let host: HTMLSpanElement;
	let basisProbe = $state<HTMLSpanElement | null>(null);
	let canvas: HTMLCanvasElement;
	let running = $state(false);
	let available = $state(false);
	let synchronize = $state<(() => void) | undefined>();

	$effect(() => { active; synchronize?.(); });

	onMount(() => {
		const scene = createAfterglowScene(canvas, host);
		available = scene !== null;
		const reducedMotion = matchMedia(REDUCED_MOTION_QUERY);
		let inView = true, disposed = false, frame = 0, last = 0;
		// Shared clock: page time minus the time this instance spent paused.
		let pausedFor = 0, pausedAt = 0;
		let elapsed = sharedClock ? performance.now() / 1000 : 0;
		let width = 0, height = 0;
		const canRun = () => Boolean(scene && active && width && height && inView && !document.hidden && !reducedMotion.matches && !disposed);

		function tick(now: number) {
			frame = 0;
			if (!canRun()) return;
			if (!last) last = now;
			const delta = now - last;
			if (delta >= 1000 / 24) {
				elapsed = sharedClock ? now / 1000 - pausedFor : elapsed + Math.min(delta, 80) / 1000;
				last = now;
				scene!.draw(elapsed);
			}
			frame = requestAnimationFrame(tick);
		}
		function sync() {
			cancelAnimationFrame(frame); frame = 0; last = 0;
			const shouldRun = canRun();
			if (sharedClock && shouldRun !== running) {
				// Resume where this instance paused instead of jumping to the page clock.
				if (shouldRun) { if (pausedAt) pausedFor += performance.now() / 1000 - pausedAt; pausedAt = 0; }
				else pausedAt = performance.now() / 1000;
			}
			running = shouldRun;
			if (shouldRun) frame = requestAnimationFrame(tick);
		}
		function resize() {
			const box = host.getBoundingClientRect();
			width = box.width; height = box.height;
			const frameBox = basisProbe?.getBoundingClientRect();
			const scaleFrame: AfterglowBasis | undefined = frameBox && frameBox.width > 0 && frameBox.height > 0
				? { width: frameBox.width, height: frameBox.height } : undefined;
			if (width > 0 && height > 0) {
				if (sharedClock && !running && !pausedAt) elapsed = performance.now() / 1000 - pausedFor;
				ongeometry?.(afterglowGeometry(width, height, scaleFrame));
				scene?.resize(width, height, undefined, scaleFrame);
				scene?.draw(elapsed);
			}
			sync();
		}
		const motionChange = () => { sync(); scene?.draw(elapsed); };
		const paletteObserver = new MutationObserver(() => {
			if (disposed) return;
			scene?.refreshPalette();
			scene?.draw(elapsed);
		});
		paletteObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'style'] });
		const resizeObserver = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(resize);
		resizeObserver?.observe(host);
		if (basisProbe) resizeObserver?.observe(basisProbe);
		const intersectionObserver = typeof IntersectionObserver === 'undefined' ? null : new IntersectionObserver(entries => {
			inView = entries.some(entry => entry.isIntersecting);
			sync();
		});
		intersectionObserver?.observe(host);
		reducedMotion.addEventListener('change', motionChange);
		document.addEventListener('visibilitychange', sync);
		synchronize = sync;
		let pointerX = 0, pointerY = 0, strength = 0, target = 0, glowFrame = 0;
		function stepGlow() {
			glowFrame = 0;
			if (disposed || !scene) return;
			strength = reducedMotion.matches ? target : strength + (target - strength) * .3;
			if (Math.abs(target - strength) < .02) strength = target;
			scene.setPointer({ x: pointerX, y: pointerY, strength });
			if (!running) scene.draw(elapsed);
			if (strength !== target) glowFrame = requestAnimationFrame(stepGlow);
		}
		function pointerMove(event: PointerEvent) {
			if (event.pointerType === 'touch' || !inView || document.hidden) return;
			const box = host.getBoundingClientRect();
			pointerX = event.clientX - box.left; pointerY = event.clientY - box.top;
			target = pointerX >= 0 && pointerY >= 0 && pointerX <= box.width && pointerY <= box.height ? 1 : 0;
			// Outside the hero with the light already faded: nothing to repaint.
			if (target === 0 && strength === 0) return;
			if (!glowFrame) glowFrame = requestAnimationFrame(stepGlow);
		}
		function pointerLeave() { target = 0; if (!glowFrame) glowFrame = requestAnimationFrame(stepGlow); }
		if (interactive) {
			window.addEventListener('pointermove', pointerMove, { passive: true });
			document.documentElement.addEventListener('pointerleave', pointerLeave);
			window.addEventListener('blur', pointerLeave);
		}
		resize();
		return () => {
			disposed = true;
			cancelAnimationFrame(frame);
			cancelAnimationFrame(glowFrame);
			if (interactive) {
				window.removeEventListener('pointermove', pointerMove);
				document.documentElement.removeEventListener('pointerleave', pointerLeave);
				window.removeEventListener('blur', pointerLeave);
			}
			resizeObserver?.disconnect();
			intersectionObserver?.disconnect();
			paletteObserver.disconnect();
			reducedMotion.removeEventListener('change', motionChange);
			document.removeEventListener('visibilitychange', sync);
		};
	});
</script>

<span bind:this={host} class="afterglow-orbit" aria-hidden="true" data-running={running} data-renderer={available ? 'canvas' : 'fallback'}>
	<canvas bind:this={canvas} class="afterglow-orbit__scene" aria-hidden="true"></canvas>
	{#if basis}<span bind:this={basisProbe} class="afterglow-orbit__basis"></span>{/if}
</span>

<style>
	.afterglow-orbit {
		display: block;
		position: absolute;
		inset: 0;
		overflow: hidden;
		pointer-events: none;
		contain: paint;
		background: var(--afterglow-artwork-base);
	}
	.afterglow-orbit__scene { display: block; width: 100%; height: 100%; }
	/* Measured only: the scale frame the host declares (falls back to the box). */
	.afterglow-orbit__basis {
		position: absolute; top: 0; left: 0; visibility: hidden; pointer-events: none;
		width: var(--afterglow-basis-width, 100%); height: var(--afterglow-basis-height, 100%);
	}
	@media (forced-colors: active) {
		.afterglow-orbit { background: Canvas; }
		.afterglow-orbit__scene { visibility: hidden; }
	}
</style>
