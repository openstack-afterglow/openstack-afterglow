<script lang="ts">
	/** Status text in dim ink with a window of full ink crossing it. Only transforms move, so the text never repaints. */
	let { text, active = false }: { text: string; active?: boolean } = $props();
	let width = $state(0);
</script>

<p class="status" role="status" aria-atomic="true">
	<span class="line" style:--line-width="{width}px" bind:clientWidth={width}>
		<span class="base">{text}</span>
		{#if active}
			<span class="window" aria-hidden="true"><span class="bright" data-text={text}></span></span>
		{/if}
	</span>
</p>

<style>
	.status { margin: 0 0 .5rem; font-size: 1.25rem; line-height: 1.4; text-align: center; overflow-wrap: anywhere; }
	.line { position: relative; display: inline-block; max-width: 100%; overflow: hidden; vertical-align: top; text-align: start; }
	.base { display: block; color: var(--color-ink-2); }
	.window { position: absolute; inset-block: 0; left: 0; width: 96px; overflow: hidden; mask-image: linear-gradient(90deg, transparent, black 35%, black 65%, transparent); animation: sheen 1.7s linear infinite; }
	/* The copy is generated content, so the text is read (and selected) once. */
	.bright { display: block; width: var(--line-width); color: var(--color-ink-0); animation: sheen-counter 1.7s linear infinite; }
	.bright::before { content: attr(data-text); }
	@keyframes sheen { from { transform: translateX(-96px); } to { transform: translateX(var(--line-width)); } }
	@keyframes sheen-counter { from { transform: translateX(96px); } to { transform: translateX(calc(-1 * var(--line-width))); } }
	@media (prefers-reduced-motion: reduce) {
		.window { display: none; animation: none; }
		.base { color: var(--color-ink-1); }
	}
</style>
