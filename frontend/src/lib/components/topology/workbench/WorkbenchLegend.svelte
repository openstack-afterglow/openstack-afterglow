<script lang="ts">
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { t } from '$lib/i18n/ns/topology';
	import { bitrate, LEVELS, widthOf } from './traffic';
	let { flowing, floating, measured, stale, at }: {
		flowing: boolean; floating: boolean; measured: boolean; stale: boolean; /** Server time of the shown rates, in seconds. */ at?: number;
	} = $props();
	const steps = $derived([
		{ width: widthOf(1e3), text: `< ${bitrate(LEVELS[0])}` },
		...LEVELS.map(from => ({ width: widthOf(from), text: `≥ ${bitrate(from)}` })),
	]);
	const time = $derived(at ? new Intl.DateTimeFormat(intlLocale(), { timeStyle: 'medium' }).format(at * 1000) : '');
</script>
<!-- 캔버스 위에 띄우지 않고 아래 줄에 둔다. 장치나 글자를 가리지 않는다. -->
<div class="legend">
	{#if flowing}
		<strong>{t('bench.traffic')}</strong>
		{#if measured}
			{#each steps as step, i (i)}<span><i class="l{i}" style:height={`${step.width}px`}></i>{step.text}</span>{/each}
			<span><i class="none"></i>{t('bench.trafficUnmeasured')}</span>
			<span>➤ {t('bench.trafficDirection')}</span>
			{#if time}<span>{t('panel.sampledAt', { time })}</span>{/if}
		{:else}<span role="status">{t(stale ? 'bench.trafficStale' : 'bench.trafficNone')}</span>{/if}
	{/if}
	{#if floating}
		<span><i class="marker"></i>{t('bench.fipPath')}</span>
		<span><i class="loose"></i>{t('bench.fipUnattached')}</span>
	{/if}
</div>

<style>
	.legend { display: flex; flex: none; flex-wrap: wrap; gap: .15rem .8rem; align-items: center; padding: .35rem .5rem; border-top: 1px solid var(--color-line); font-size: .75rem; color: var(--color-ink-2); font-variant-numeric: tabular-nums; }
	strong { color: var(--color-ink-1); font-weight: 600; }
	span { display: inline-flex; gap: .3rem; align-items: center; }
	i { flex: none; width: 20px; border-radius: 1px; background: var(--tone); }
	.l0 { --tone: var(--color-chart-1); } .l1 { --tone: var(--color-chart-6); } .l2 { --tone: var(--color-chart-4); } .l3 { --tone: var(--color-warm); }
	.none { --tone: var(--color-ink-3); height: 1.5px; }
	.marker { height: 9px; background: color-mix(in srgb, var(--color-topology-external) 30%, transparent); }
	.loose { height: 11px; border: 1px dashed var(--color-topology-external); border-radius: 3px; background: none; }
</style>
