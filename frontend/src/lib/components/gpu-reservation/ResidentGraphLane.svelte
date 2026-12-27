<script lang="ts">
	import { graphPath, laneSeries, type HistoryTile, type ResidentGraph } from '$lib/utils/residentMetrics';

	/** The graph of one lane. Each loaded part keeps its place on the axis, so loading more never moves it. */
	interface Props {
		tiles: readonly HistoryTile[];
		residentId: string;
		gpu?: number;
		graph: ResidentGraph;
		max: number;
		now: number;
		/** Pixels from the start of the axis. */
		x: (at: number) => number;
	}
	let { tiles, residentId, gpu, graph, max, now, x }: Props = $props();
	const HEIGHT = 48;
</script>

{#each tiles as tile (tile.start)}
	{@const end = Math.min(now, tile.start + tile.count * tile.step)}
	{@const main = laneSeries(tile.lanes.get(residentId), graph.metrics[0], gpu)}
	{@const second = graph.metrics[1] ? laneSeries(tile.lanes.get(residentId), graph.metrics[1], gpu) : undefined}
	{#if end > tile.start && (main?.values.length || second?.values.length)}
		<svg class="chart" viewBox="0 0 {(end - tile.start) / tile.step} {HEIGHT}" preserveAspectRatio="none" aria-hidden="true"
			style:left="{x(tile.start)}px" style:width="{x(end) - x(tile.start)}px">
			{#if main?.values.length}
				{@const path = graphPath(main.values, max, HEIGHT)}
				<path d={path.area} class="area" /><path d={path.line} class="main" vector-effect="non-scaling-stroke" />
			{/if}
			{#if second?.values.length}<path d={graphPath(second.values, max, HEIGHT).line} class="second" vector-effect="non-scaling-stroke" />{/if}
		</svg>
	{/if}
{/each}

<style>
	/* 0 to the upper end of the scale is the whole height of the lane. An SVG needs an explicit height to stretch,
	   and it lies above the booking blocks so that high values stay visible. */
	.chart { position: absolute; top: 0.1875rem; height: calc(100% - 0.375rem); overflow: visible; z-index: 2; pointer-events: none; }
	.area { fill: color-mix(in oklab, var(--color-chart-1) 22%, transparent); }
	.main, .second { fill: none; stroke-width: 1.5; stroke-linejoin: round; }
	.main { stroke: var(--color-chart-1); }
	.second { stroke: var(--color-warm); stroke-dasharray: 5 3; }
</style>
