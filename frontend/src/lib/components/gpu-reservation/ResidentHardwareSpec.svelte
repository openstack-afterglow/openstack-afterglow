<script lang="ts">
	import { Pill } from '$lib/components/ui';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { t } from '$lib/i18n/ns/gpu-external';
	import type { ResidentHardware } from '$lib/types/gpuReservation';
	import { formatMeasure } from '$lib/utils/residentMetrics';

	let { hardware }: { hardware: ResidentHardware } = $props();
	const capacity = (bytes: number | null | undefined) => formatMeasure(bytes, 'B', intlLocale());
</script>

{#if hardware.architecture || hardware.cpu_model || hardware.memory_kind || hardware.system_memory_bytes != null}
	<div class="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-2 [overflow-wrap:anywhere]">
		{#if hardware.architecture}<Pill size="xs">{hardware.architecture}</Pill>{/if}
		{#if hardware.cpu_model}<span>{hardware.cpu_model}</span>{/if}
		{#if hardware.memory_kind === 'unified'}
			<span>{t('hardware.unified')}{#if hardware.system_memory_bytes != null}: {capacity(hardware.system_memory_bytes)}{/if}</span>
		{:else}
			{#if hardware.system_memory_bytes != null}<span>{t('hardware.ram')}: {capacity(hardware.system_memory_bytes)}</span>{/if}
			{#if hardware.dedicated_vram_bytes != null}<span>{t('hardware.vram')}: {capacity(hardware.dedicated_vram_bytes)}</span>{/if}
		{/if}
	</div>
{/if}
