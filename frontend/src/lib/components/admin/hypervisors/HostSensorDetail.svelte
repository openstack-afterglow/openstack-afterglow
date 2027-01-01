<script lang="ts">
	import { formatNumber } from '$lib/utils/format';
	import { t } from '$lib/i18n/ns/admin-compute';
	import SensorReadingCell from './SensorReadingCell.svelte';
	import { sensorValue } from './sensorValue';
	import { gpuFor, type HostRow, type HostSources } from './hostInventory';
	import { gpuSummary, otherChips, sensorGap, sensorsOf, type Unavailable } from './hostSensors';

	/** Every temperature sensor of one host and every GPU of its servers, including the ones nothing can read. */
	let { row, sources }: { row: HostRow; sources: HostSources } = $props();

	const host = $derived(sensorsOf(row, sources.sensors.data));
	const temperatureGap = $derived(sensorGap(sources, 'temperature'));
	const gpuGap = $derived(sensorGap(sources, 'gpu'));
	const gpu = $derived(gpuSummary(row, sources));
	const freeModels = $derived(row.allocation
		? (gpuFor(row.allocation, sources.gpu).host?.gpu_groups ?? []).filter((group) => group.total > group.used)
			.map((group) => `${group.device_name} ${formatNumber(group.total - group.used)}`).join(', ')
		: '');
	const gapText = (gap: Unavailable) => t(gap === 'loading' ? 'hostSensors.pending' : `hostTable.sourceState.${gap}`);
</script>

<div class="grid gap-x-8 gap-y-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)]">
	<section class="min-w-0 space-y-2" aria-label={t('hostSensors.section.temperature')}>
		<h3 class="font-medium text-ink-0">{t('hostSensors.section.temperature')}</h3>
		{#if temperatureGap}<p>{gapText(temperatureGap)}</p>
		{:else if !host}<p>{t('hostSensors.noExporterHelp')}</p>
		{:else if !host.sensors.length}<p>{t('hostSensors.noSensorsHelp')}</p>
		{:else}
			{#if host.cpu}
				<div class="max-w-64">
					<p>{t('hostSensors.cpuPackage', { count: host.cpu.packages })}</p>
					<SensorReadingCell value={host.cpu.value} unit="°C" series={host.cpu.series} label={t('hostTable.column.cpu_temperature')} />
				</div>
			{:else}<p>{t('hostSensors.noCpuSensorHelp')}</p>{/if}
			<dl class="sensor-list">
				{#each otherChips(host) as chip (chip.id)}
					<dt class="font-mono" title={chip.id}>{chip.chip}</dt>
					<dd>{#each chip.sensors as sensor (sensor.sensor)}<span class="sensor">{sensor.label ?? sensor.sensor} <span class="text-ink-0">{sensor.value === null ? t('hostHealth.unmeasured') : sensorValue(sensor.value, '°C')}</span></span>{' '}{/each}</dd>
				{/each}
			</dl>
		{/if}
	</section>
	{#if row.allocation && (gpu || gpuGap)}
		<section class="min-w-0 space-y-2" aria-label={t('hostSensors.section.gpu')}>
			<h3 class="font-medium text-ink-0">{t('hostSensors.section.gpu')}</h3>
			{#if gpuGap}<p>{gapText(gpuGap)}</p>
			{:else if gpu}
				<ul class="gpu-list">
					{#each gpu.guests as guest (guest.id)}
						{#each guest.gpus as reading (reading.index)}
							<li class="gpu-row">
								<div class="min-w-0"><p class="break-words text-ink-0">{guest.name}</p><p class="break-words">{t('hostSensors.gpuIndex', { index: reading.index })}{#if reading.model}{' · '}{reading.model}{/if}</p></div>
								<div class="min-w-0"><p>{t('hostSensors.temperature')}</p><SensorReadingCell value={reading.temperature} unit="°C" series={reading.temperature_series} label={t('hostSensors.temperature')} /></div>
								<div class="min-w-0"><p>{t('hostSensors.utilization')}</p><SensorReadingCell value={reading.utilization} unit="%" series={reading.utilization_series} label={t('hostSensors.utilization')} /></div>
							</li>
						{/each}
						{#if guest.reason}
							<li><p class="break-words text-ink-0">{guest.name}</p><p>{t('hostSensors.noDataCount', { count: guest.gpu_count - guest.gpus.length })} · {t(`hostSensors.reason.${guest.reason}`)}</p></li>
						{/if}
					{/each}
					{#if gpu.unattributed}<li>{t('hostSensors.noDataCount', { count: gpu.unattributed })} · {t('hostSensors.unattributed')}</li>{/if}
					{#if gpu.free}<li><p class="text-ink-0">{t('hostSensors.idleCount', { count: gpu.free })}{#if freeModels}{' · '}{freeModels}{/if}</p><p>{t('hostSensors.idleHelp')}</p></li>{/if}
				</ul>
				{#if gpu.free === null}<p>{t('hostSensors.freeUnknown')}</p>{/if}
			{/if}
		</section>
	{/if}
</div>
<p>{t('hostSensors.trendNote')}</p>

<style>
	.sensor-list { display: grid; grid-template-columns: fit-content(40%) minmax(0, 1fr); gap: 0.25rem 0.75rem; margin: 0; }
	.sensor-list dt { overflow-wrap: anywhere; }
	.sensor-list dd { min-width: 0; margin: 0; font-variant-numeric: tabular-nums; }
	.sensor { display: inline-block; margin-right: 0.75rem; overflow-wrap: anywhere; }
	.gpu-list { display: grid; gap: 0.75rem; margin: 0; padding: 0; list-style: none; }
	.gpu-row { display: grid; grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr) minmax(0, 1fr); gap: 0.25rem 1rem; }
	@media (max-width: 1023px) { .gpu-row { grid-template-columns: repeat(2, minmax(0, 1fr)); } .gpu-row > :first-child { grid-column: 1 / -1; } }
</style>
