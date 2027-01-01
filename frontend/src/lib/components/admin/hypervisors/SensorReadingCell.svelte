<script lang="ts">
	import Spark from '$lib/components/ui/Spark.svelte';
	import type { SensorPoint } from '$lib/types/hostSensors';
	import { t } from '$lib/i18n/ns/admin-compute';
	import { unbrokenTail } from './hostSensors';
	import { sensorValue, type SensorUnit } from './sensorValue';

	/** One measured value with its trend. A table cell is as tall as the other measured cells. */
	let { value, unit, series, label, compact = false }: {
		value: number | null;
		unit: SensorUnit;
		series: SensorPoint[];
		label: string;
		compact?: boolean;
	} = $props();
	const values = $derived(value === null ? [] : unbrokenTail(series));
	const text = $derived(value === null ? t('hostHealth.unmeasured') : sensorValue(value, unit));
</script>

<div class="min-w-0" role="group" aria-label={`${label}: ${text}`}>
	<span class="block text-xs text-ink-0 tabular-nums">{text}</span>
	{#if compact}
		<div class="mt-1 h-[22px] w-full">{#if values.length >= 2}<Spark data={values} height={22} area={false} class="w-full" />{/if}</div>
	{:else if values.length >= 2}
		<Spark data={values} height={22} area={false} class="mt-1 w-full" />
		<span class="block mt-1 text-xs text-ink-2 tabular-nums">{t('hostHealth.range', { min: sensorValue(Math.min(...values), unit), max: sensorValue(Math.max(...values), unit) })}</span>
	{:else}<span class="block h-[26px] text-xs text-ink-2">{value === null ? '—' : t('hostHealth.awaitingTrend')}</span>{/if}
</div>
