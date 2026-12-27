<script lang="ts">
	import { MOTION_DURATION_MS } from '$lib/design/tokens';
	import { canAnimate } from '$lib/utils/motion';

	interface Props {
		value: number;
		format?: (value: number) => string;
		duration?: number;
		class?: string;
	}

	let { value, format = String, duration = MOTION_DURATION_MS.data, class: className = '' }: Props = $props();
	let node = $state<HTMLSpanElement>();
	const text = $derived(format(value));
	let previous: { value: number; text: string } | undefined;
	const digit = /\p{Nd}/u;

	$effect(() => {
		const host = node;
		const next = { value, text };
		const ms = duration;
		if (!host) return;
		const prior = previous;
		previous = next;
		if (!prior || !Number.isFinite(prior.value) || !Number.isFinite(next.value)
			|| prior.value === next.value || prior.text === next.text || !(ms > 0)
			|| !canAnimate(host) || !host.getClientRects().length) return;

		// Keep the exact string in the accessibility tree and in layout. Only the
		// visual copy rolls; never count from zero or announce intermediate digits.
		const overlay = document.createElement('span');
		overlay.className = 'number-reels';
		overlay.setAttribute('aria-hidden', 'true');
		const outgoing = Array.from(prior.text).filter((char) => digit.test(char));
		let remaining = Array.from(next.text).filter((char) => digit.test(char)).length;
		const direction = next.value > prior.value ? 1 : -1;
		const animations: Animation[] = [];
		for (const char of next.text) {
			const from = digit.test(char) ? outgoing[outgoing.length - remaining--] : undefined;
			if (from === undefined || from === char) {
				overlay.append(char);
				continue;
			}
			const reel = document.createElement('span');
			reel.className = 'number-reel';
			const oldDigit = document.createElement('span');
			oldDigit.textContent = from;
			const newDigit = document.createElement('span');
			newDigit.textContent = char;
			reel.append(newDigit, oldDigit);
			overlay.append(reel);
			const options = { duration: ms, easing: 'cubic-bezier(.2,.7,.3,1)', fill: 'both' } as const;
			animations.push(
				oldDigit.animate([{ transform: 'translateY(0)' }, { transform: `translateY(${-direction * 100}%)` }], options),
				newDigit.animate([{ transform: `translateY(${direction * 100}%)` }, { transform: 'translateY(0)' }], options),
			);
		}
		if (!animations.length) return;
		host.append(overlay);
		host.dataset.rolling = '';
		const remove = () => {
			if (!overlay.parentNode) return;
			overlay.remove();
			delete host.dataset.rolling;
		};
		void Promise.allSettled(animations.map((animation) => animation.finished)).then(remove);
		return () => {
			remove();
			for (const animation of animations) animation.cancel();
		};
	});
</script>

<span bind:this={node} class="animated-number {className}"><span class="number-value">{text}</span></span>

<style>
	.animated-number { position: relative; display: inline-block; font-variant-numeric: tabular-nums; white-space: nowrap; }
	.animated-number:global([data-rolling]) .number-value { opacity: 0; }
	.animated-number :global(.number-reels) { position: absolute; inset: 0; pointer-events: none; }
	.animated-number :global(.number-reel) { display: inline-grid; overflow: clip; vertical-align: top; }
	.animated-number :global(.number-reel > span) { grid-area: 1 / 1; }
	@media (prefers-reduced-motion: reduce) {
		.animated-number:global([data-rolling]) .number-value { opacity: 1; }
		.animated-number :global(.number-reels) { display: none; }
	}
</style>
