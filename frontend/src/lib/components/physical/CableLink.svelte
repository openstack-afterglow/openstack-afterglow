<script lang="ts">
	import { CABLE_TONE, type CableTone } from './ports';

	interface Props {
		/** SVG path data (see orthogonalPath / verticalPath). */
		d: string;
		tone: CableTone | 'virtual';
		/** Moving dashes for a cable with observed traffic; off under prefers-reduced-motion. */
		animated?: boolean;
		/** Native tooltip; the textual cable list next to the diagram is the accessible equivalent. */
		title?: string;
		id?: string;
	}

	let { d, tone, animated = false, title, id }: Props = $props();
	const stroke = $derived(tone === 'virtual' ? 'var(--color-topology-internal)' : CABLE_TONE[tone]);
</script>

<g class="cable" data-cable-tone={tone} data-cable-id={id} style:--cable-tone={stroke}>
	{#if title}<title>{title}</title>{/if}
	<path {d} class="sheath" />
	<path {d} class="core" class:dashed={tone !== 'verified'} class:animated={animated && tone === 'verified'} />
</g>

<style>
	.cable path { fill: none; stroke-linecap: round; stroke-linejoin: round; }
	.sheath { stroke: var(--color-surface-base); stroke-width: 5; opacity: 0.85; }
	.core { stroke: var(--cable-tone); stroke-width: 2.25; }
	[data-cable-tone='virtual'] .core { stroke-width: 1.5; }
	.dashed { stroke-dasharray: 5 4; }
	[data-cable-tone='unknown'] .core { stroke-dasharray: 2 4; }
	.animated { stroke-dasharray: 8 6; animation: flow 1.4s linear infinite; }
	@keyframes flow { to { stroke-dashoffset: -28; } }
	@media (prefers-reduced-motion: reduce) { .animated { animation: none; stroke-dasharray: none; } }
</style>
