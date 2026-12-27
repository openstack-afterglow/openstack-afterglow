<script lang="ts">
	import { t } from '$lib/i18n/ns/gpu-resident';
	import type { GpuReservationMode } from '$lib/types/gpuReservation';

	let { mode, onselect, locked = false, residentAvailable = true, onDemandAvailable = true }: {
		mode: GpuReservationMode; onselect: (mode: GpuReservationMode) => void;
		locked?: boolean; residentAvailable?: boolean; onDemandAvailable?: boolean;
	} = $props();
	const id = $props.id();
	const modes = ['resident', 'on_demand'] as const;
</script>

<fieldset class="min-w-0 space-y-2" disabled={locked}>
	<legend class="mb-2 text-sm font-medium text-ink-0">{t('power.title')}</legend>
	{#each modes as choice (choice)}
		<label class="flex min-h-11 items-start gap-3 rounded-lg border border-line p-3">
			<input type="radio" name={`${id}-power`} value={choice} checked={choice === mode}
				disabled={choice === 'resident' ? !residentAvailable : !onDemandAvailable} aria-describedby={`${id}-${choice}`}
				class="mt-1 accent-accent" onchange={() => onselect(choice)} />
			<span class="text-sm">
				<span class="font-medium text-ink-0">{choice === 'resident' ? t('power.resident') : t('power.onDemand')}</span>
				<span id={`${id}-${choice}`} class="block text-ink-2">{choice === 'resident' ? t('power.residentHelp') : t('power.onDemandHelp')}</span>
			</span>
		</label>
	{/each}
</fieldset>
