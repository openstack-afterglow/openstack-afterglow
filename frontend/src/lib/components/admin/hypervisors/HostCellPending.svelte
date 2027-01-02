<script lang="ts">
	import { characterStep, skeletonCell } from '$lib/components/ui/characterTicker';

	/** Holds one cell's place until its source answers. Moving characters are decorative; the label is the state. */
	let { label, offset = 0 }: { label: string; offset?: number } = $props();
</script>

<span class="cell-pending" title={label}><span aria-hidden="true" data-art={skeletonCell($characterStep, offset)}></span><span class="sr-only">{label}</span></span>

<style>
	.cell-pending { display: block; min-width: 0; overflow: hidden; white-space: pre; line-height: 1rem; font-size: 0.75rem; color: var(--color-ink-2); }
	[data-art]::before { content: attr(data-art); font-family: var(--font-mono); }
</style>
