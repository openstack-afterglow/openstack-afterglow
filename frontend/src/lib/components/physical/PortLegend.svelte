<script lang="ts">
	import { t } from '$lib/i18n/ns/physical-ports';
	import PortJack from './PortJack.svelte';

	let { cables = true }: { cables?: boolean } = $props();
	const speeds = [
		{ key: '10g', mbps: 10_000 },
		{ key: '1g', mbps: 1_000 },
		{ key: '25g', mbps: 25_000 },
		{ key: '100m', mbps: 100 },
	] as const;
</script>

<div class="legend" role="group" aria-label={t('legend.title')}>
	<span class="group">
		{#each speeds as speed (speed.key)}<span class="item"><PortJack name={t(`legend.speed.${speed.key}`)} speedMbps={speed.mbps} state="up" size="sm" /><span>{t(`legend.speed.${speed.key}`)}</span></span>{/each}
		<span class="item"><PortJack name={t('state.down')} state="down" size="sm" /><span>{t('state.down')}</span></span>
		<span class="item"><PortJack name={t('state.unknown')} state="unknown" size="sm" /><span>{t('state.unknown')}</span></span>
	</span>
	{#if cables}
		<span class="group">
			<span class="item"><span class="wire verified" aria-hidden="true"></span>{t('cable.verified')}</span>
			<span class="item"><span class="wire declared" aria-hidden="true"></span>{t('cable.declared')}</span>
			<span class="item"><span class="wire conflict" aria-hidden="true"></span>{t('cable.conflict')}</span>
			<span class="item"><span class="wire unknown" aria-hidden="true"></span>{t('cable.unknown')}</span>
			<span class="item"><span class="wire virtual" aria-hidden="true"></span>{t('cable.virtual')}</span>
		</span>
	{/if}
</div>

<style>
	.legend { display: flex; flex-wrap: wrap; gap: 0.5rem 1.25rem; font-size: 0.75rem; color: var(--color-ink-2); }
	.group { display: flex; flex-wrap: wrap; gap: 0.375rem 0.875rem; align-items: center; }
	.item { display: inline-flex; align-items: center; gap: 0.3rem; }
	.wire { display: inline-block; width: 1.5rem; border-top: 2px solid var(--color-chart-2); }
	.declared { border-top: 2px dashed var(--color-chart-1); }
	.conflict { border-top: 2px dashed var(--color-state-warning); }
	.unknown { border-top: 2px dotted var(--color-line-2); }
	.virtual { border-top: 2px dashed var(--color-topology-internal); }
</style>
