<script lang="ts">
	import { t } from '$lib/i18n/ns/topology';
	import type { TrafficHistoryPoint, TrafficRate } from '$lib/types/topology';
	import AnimatedNumber from '$lib/components/ui/AnimatedNumber.svelte';
	import TrafficSparkline from '../canvas/TrafficSparkline.svelte';
	import { bitrate } from './traffic';
	let { rate, series, range, note = '' }: { rate?: TrafficRate; series: TrafficHistoryPoint[]; /** What the samples cover. */ range: string; note?: string } = $props();
</script>
<h4>{t('bench.observedRate')}</h4>
{#if rate}
	<dl>
		<div><dt>{t('sparkline.rx')}</dt><dd><AnimatedNumber value={rate.rx_bps} format={bitrate} /></dd></div>
		<div><dt>{t('sparkline.tx')}</dt><dd><AnimatedNumber value={rate.tx_bps} format={bitrate} /></dd></div>
	</dl>
{:else}<p>{t('bench.trafficUnmeasured')}</p>{/if}
{#if series.length > 1}<TrafficSparkline {series} rangeLabel={range} />
{:else if rate}<p>{t('bench.trafficWaiting')}</p>{/if}
{#if note}<p>{note}</p>{/if}

<style>
	h4 { margin: .55rem 0 .25rem; font-weight: 650; }
	p { margin-block: .3rem; color: var(--color-ink-2); font-size: .8125rem; }
	dl { display: grid; grid-template-columns: 1fr 1fr; gap: .5rem; margin: .3rem 0; }
	dt { color: var(--color-ink-2); font-size: .75rem; }
	dd { font-size: 1rem; font-weight: 600; font-variant-numeric: tabular-nums; }
</style>
