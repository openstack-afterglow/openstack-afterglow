<script lang="ts">
	import { api } from '$lib/api/client';
	import { apiMut } from '$lib/api/mutations';
	import { Alert, Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { auth } from '$lib/stores/auth';
	import type { GpuReservationMode } from '$lib/types/gpuReservation';
	import { reservationErrorText, withLocalizedReservationErrors } from '$lib/utils/gpuReservationErrors';

	interface Props {
		mode: GpuReservationMode;
		onchanged: () => void | Promise<void>;
	}

	let { mode, onchanged }: Props = $props();

	let choice = $state<GpuReservationMode>('on_demand');
	let saving = $state(false);
	let error = $state('');

	// Follow the server's mode after every reload, but never overwrite a choice being made.
	$effect(() => {
		choice = mode;
	});

	const options = $derived<{ value: GpuReservationMode; name: string; summary: string; benefit: string; tradeoff: string }[]>([
		{
			value: 'on_demand',
			name: t('mode.onDemand.name'),
			summary: t('mode.onDemand.summary'),
			benefit: t('mode.onDemand.benefit'),
			tradeoff: t('mode.onDemand.tradeoff'),
		},
		{
			value: 'resident',
			name: t('mode.resident.name'),
			summary: t('mode.resident.summary'),
			benefit: t('mode.resident.benefit'),
			tradeoff: t('mode.resident.tradeoff'),
		},
	]);

	async function apply(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		const token = $auth.token;
		const projectId = $auth.projectId;
		if (!token || !projectId || choice === mode || saving) return;
		saving = true;
		error = '';
		try {
			await apiMut(t('mode.apply'), () => withLocalizedReservationErrors(() => api.put('/api/v1/gpu-reservations/settings', { mode: choice }, token, projectId)));
			await onchanged();
		} catch (caught) {
			error = reservationErrorText(caught, t('error.generic'));
		} finally {
			saving = false;
		}
	}
</script>

<section aria-labelledby="gpu-mode-title" aria-busy={saving} class="min-w-0 rounded-lg border border-line bg-surface-base p-4 md:p-6">
	<h2 id="gpu-mode-title" class="text-lg font-semibold text-ink-0">{t('mode.title')}</h2>
	<p class="mt-1 text-sm text-ink-2">{t('mode.description')}</p>
	<!-- Contain the absolutely positioned legend inside the dashboard scroller. -->
	<form class="relative mt-4 space-y-4" onsubmit={apply}>
		<fieldset class="grid gap-3 md:grid-cols-2">
			<legend class="sr-only">{t('mode.title')}</legend>
			{#each options as option (option.value)}
				<label class="mode-option flex min-h-11 cursor-pointer gap-3 rounded-md border p-4" class:mode-selected={choice === option.value}>
					<input class="mt-1 shrink-0" type="radio" name="gpu-reservation-mode" value={option.value} bind:group={choice} />
					<span class="min-w-0 space-y-1">
						<span class="block font-medium text-ink-0">{option.name}</span>
						<span class="block text-sm text-ink-1">{option.summary}</span>
						<span class="block text-sm text-ink-2">{option.benefit}</span>
						<span class="block text-sm text-ink-2">{option.tradeoff}</span>
					</span>
				</label>
			{/each}
		</fieldset>
		{#if error}<Alert tone="danger">{error}</Alert>{/if}
		<Button type="submit" disabled={saving || choice === mode} ariaBusy={saving}>{t('mode.apply')}</Button>
	</form>
</section>

<style>
	.mode-option {
		border-color: var(--color-line);
		background: var(--color-surface-base);
	}
	.mode-selected {
		border-color: var(--color-accent);
		background: color-mix(in oklab, var(--color-accent) 8%, var(--color-surface-base));
	}
	.mode-option:focus-within {
		outline: 2px solid var(--color-accent);
		outline-offset: 2px;
	}
</style>
