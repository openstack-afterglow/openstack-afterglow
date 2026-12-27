<script lang="ts">
	import { Pill } from '$lib/components/ui';
	import { t as te } from '$lib/i18n/ns/gpu-external';
	import { t } from '$lib/i18n/ns/gpu-metrics';
	import ResidentHardwareSpec from './ResidentHardwareSpec.svelte';
	import type { ResidentGpu, ResidentHardware } from '$lib/types/gpuReservation';
	import { gpuModels } from '$lib/utils/residentGpu';

	/** One label for each GPU model. Long names wrap inside of their label, so nothing is cut or leaves the column. */
	interface Props {
		row: ResidentHardware & { gpu_profile: string; gpu_count: number; gpus?: ResidentGpu[] | null };
		/** Models to show before the rest is folded behind a button. */
		limit?: number;
	}
	let { row, limit = Infinity }: Props = $props();
	let open = $state(false);
	const models = $derived(gpuModels(row));
	const folded = $derived(models.length > limit);
	const shown = $derived(folded && !open ? models.slice(0, limit) : models);
</script>

<ul class="gpu-spec" aria-label="GPU">
	{#each shown as gpu, index (index)}<li><Pill size="xs" class="gpu-model">{gpu.model} × {gpu.count}</Pill></li>
	{:else}<li><Pill size="xs" class="gpu-model">{te('noGpu')}</Pill></li>{/each}
	{#if folded}
		<li><button type="button" aria-expanded={open} onclick={() => (open = !open)}>{open ? t('spec.fewer') : t('spec.more', { count: models.length - limit })}</button></li>
	{/if}
</ul>
<ResidentHardwareSpec hardware={row} />

<style>
	.gpu-spec { display: flex; flex-wrap: wrap; gap: 0.25rem; min-width: 0; max-width: 100%; }
	li { display: flex; min-width: 0; max-width: 100%; }
	.gpu-spec :global(.gpu-model) {
		min-width: 0;
		max-width: 100%;
		border-radius: 0.625rem;
		white-space: normal;
		overflow-wrap: anywhere;
		line-height: 1.35;
	}
	button {
		min-height: 1.5rem;
		padding-inline: 0.375rem;
		border-radius: var(--radius-md);
		color: var(--color-accent);
		font-size: var(--type-identifier);
		text-decoration: underline;
		text-underline-offset: 2px;
	}
	button:focus-visible { outline: 2px solid var(--color-accent); }
	@media (pointer: coarse) { button { min-height: var(--control-touch-height); padding-inline: 0.75rem; } }
</style>
