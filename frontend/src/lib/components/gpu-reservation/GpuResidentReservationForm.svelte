<script lang="ts">
	import { api } from '$lib/api/client';
	import { apiMut } from '$lib/api/mutations';
	import { Alert, Button, DateTimePicker, Field, SelectInput, TextareaInput } from '$lib/components/ui';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { t as ti } from '$lib/i18n/ns/instance';
	import { auth, canWrite } from '$lib/stores/auth';
	import type { GpuReservation, ResidentInstance } from '$lib/types/gpuReservation';
	import type { Keypair } from '$lib/types/keypair';
	import { reservationErrorText, withLocalizedReservationErrors } from '$lib/utils/gpuReservationErrors';
	import {
		MAX_HORIZON_MS,
		MAX_RESERVATION_MS,
		isValidSshPublicKey,
		nextQuarterHour,
		reservationWindowInvalid,
	} from '$lib/utils/gpuReservationWindow';
	import { fromLocalDateTime, toLocalDateTime } from '$lib/utils/instanceUsage';

	interface Props {
		residents: ResidentInstance[];
		keypairs: Keypair[];
		editing: GpuReservation | null;
		loading: boolean;
		timezone: string;
		onsaved: () => void | Promise<void>;
		oncancel: () => void;
	}

	let { residents, keypairs, editing, loading, timezone, onsaved, oncancel }: Props = $props();

	const firstStart = nextQuarterHour();
	let residentId = $state('');
	let keySource = $state<'keypair' | 'paste'>('keypair');
	let keyName = $state('');
	let publicKey = $state('');
	let publicKeyError = $state('');
	let startsLocal = $state(toLocalDateTime(firstStart.toISOString()));
	let endsLocal = $state(toLocalDateTime(new Date(firstStart.getTime() + 3_600_000).toISOString()));
	let saving = $state(false);
	let error = $state('');

	const readyResidents = $derived(residents.filter((resident) => resident.status !== 'removing'));
	const windowInvalid = $derived(reservationWindowInvalid(startsLocal, endsLocal));
	const startMax = $derived(toLocalDateTime(new Date(Date.now() + MAX_HORIZON_MS).toISOString()));
	const endMax = $derived.by(() => {
		const start = fromLocalDateTime(startsLocal);
		return start ? toLocalDateTime(new Date(Date.parse(start) + MAX_RESERVATION_MS).toISOString()) : undefined;
	});
	const missingKey = $derived(keySource === 'keypair' ? !keyName : !publicKey.trim());
	const canSubmit = $derived(Boolean($canWrite && !loading && !saving && residentId && !missingKey && !windowInvalid));

	// A correction must clear the previous complaint instead of leaving it beside the fixed key.
	$effect(() => {
		publicKey;
		publicKeyError = '';
	});

	$effect(() => {
		if (!residentId && readyResidents.length) residentId = readyResidents[0].resident_id;
		if (!keyName && keypairs.length) keyName = keypairs[0].name;
		if (!keypairs.length && keySource === 'keypair') keySource = 'paste';
	});

	// Entering edit mode loads that reservation's window; the key must be chosen again.
	$effect(() => {
		if (!editing) return;
		residentId = editing.resident_id ?? residentId;
		startsLocal = toLocalDateTime(editing.starts_at);
		endsLocal = toLocalDateTime(editing.ends_at);
		error = '';
	});

	function reset(): void {
		const start = nextQuarterHour();
		startsLocal = toLocalDateTime(start.toISOString());
		endsLocal = toLocalDateTime(new Date(start.getTime() + 3_600_000).toISOString());
		publicKey = '';
		publicKeyError = '';
		error = '';
	}

	async function submit(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (!canSubmit) return;
		if (keySource === 'paste' && !isValidSshPublicKey(publicKey)) {
			publicKeyError = t('reserve.publicKeyInvalid');
			document.getElementById('gpu-resident-public-key')?.focus();
			return;
		}
		const startsAt = fromLocalDateTime(startsLocal);
		const endsAt = fromLocalDateTime(endsLocal);
		const token = $auth.token;
		const projectId = $auth.projectId;
		if (!startsAt || !endsAt || !token || !projectId) return;
		const key = keySource === 'keypair' ? { key_name: keyName } : { ssh_public_key: publicKey.trim() };
		saving = true;
		error = '';
		try {
			if (editing) {
				await apiMut(t('reserve.title'), () => withLocalizedReservationErrors(() => api.put(
					`/api/v1/gpu-reservations/resident/${editing!.reservation_id}`,
					{ revision: editing!.revision, starts_at: startsAt, ends_at: endsAt, ...key },
					token,
					projectId,
				)), { successMessage: t('reserve.done') });
			} else {
				const reservationId = crypto.randomUUID();
				await apiMut(t('reserve.title'), () => withLocalizedReservationErrors(() => api.post(
					'/api/v1/gpu-reservations/resident',
					{ reservation_id: reservationId, resident_id: residentId, starts_at: startsAt, ends_at: endsAt, ...key },
					token,
					projectId,
					{ idempotencyKey: reservationId },
				)), { successMessage: t('reserve.done') });
			}
			reset();
			await onsaved();
		} catch (caught) {
			error = reservationErrorText(caught, t('error.generic'));
		} finally {
			saving = false;
		}
	}
</script>

{#if $canWrite}
	<section aria-labelledby="gpu-resident-booking-title" aria-busy={saving} class="min-w-0 rounded-lg border border-line bg-surface-base p-4 md:p-6">
		<div class="mb-4 flex flex-wrap items-start justify-between gap-3">
			<div>
				<h2 id="gpu-resident-booking-title" class="text-lg font-semibold text-ink-0">{editing ? ti('gpuReservation.edit') : t('reserve.title')}</h2>
				<p class="mt-1 text-sm text-ink-2">{ti('gpuReservation.timezone', { zone: timezone })}</p>
			</div>
			{#if editing}<Button variant="subtle" onclick={() => { reset(); oncancel(); }}>{tc('actions.cancel')}</Button>{/if}
		</div>

		{#if readyResidents.length === 0 && !loading}
			<Alert tone="warning">{t('reserve.noLanes')}</Alert>
		{:else}
			<form class="space-y-5" onsubmit={submit}>
				<div class="grid gap-4 md:grid-cols-2">
					<Field label={t('reserve.lane')} for="gpu-resident-lane" required>
						<SelectInput id="gpu-resident-lane" name="resident_id" bind:value={residentId} required disabled={loading || Boolean(editing)}>
							<option value="">{t('reserve.selectLane')}</option>
							{#each readyResidents as resident (resident.resident_id)}
								<option value={resident.resident_id}>{resident.name} · {resident.gpu_profile} ×{resident.gpu_count}</option>
							{/each}
						</SelectInput>
					</Field>
				</div>

				<fieldset class="space-y-3">
					<legend class="mb-2 text-sm font-medium text-ink-1">{t('reserve.keySource')}</legend>
					<div class="flex flex-wrap gap-4">
						<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="radio" name="gpu-resident-key-source" bind:group={keySource} value="keypair" disabled={keypairs.length === 0} onchange={() => (publicKeyError = '')} />{t('reserve.keypair')}</label>
						<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="radio" name="gpu-resident-key-source" bind:group={keySource} value="paste" onchange={() => (publicKeyError = '')} />{t('reserve.pastedKey')}</label>
					</div>
					{#if keySource === 'keypair'}
						<Field label={ti('gpuReservation.sshKey')} for="gpu-resident-keypair" required>
							<SelectInput id="gpu-resident-keypair" name="key_name" bind:value={keyName} required disabled={loading || keypairs.length === 0}>
								<option value="">{ti('gpuReservation.selectKey')}</option>
								{#each keypairs as keypair (keypair.name)}<option value={keypair.name}>{keypair.name}</option>{/each}
							</SelectInput>
						</Field>
					{:else}
						<Field label={t('reserve.publicKey')} for="gpu-resident-public-key" required help={t('reserve.publicKeyHint')} error={publicKeyError}>
							<TextareaInput id="gpu-resident-public-key" bind:value={publicKey} rows={3} maxlength={1400} required ariaInvalid={Boolean(publicKeyError)} />
						</Field>
					{/if}
				</fieldset>
				<p class="text-sm text-ink-2">{t('reserve.accountNote')}</p>

				<div class="grid gap-5 xl:grid-cols-2">
					<Field label={ti('gpuReservation.start')} for="gpu-resident-start" required>
						<DateTimePicker id="gpu-resident-start" value={startsLocal} min={toLocalDateTime(new Date().toISOString())} max={startMax} onchange={(value) => (startsLocal = value)} ariaLabel={ti('gpuReservation.start')} ariaDescribedby={windowInvalid ? 'gpu-resident-window-error' : undefined} invalid={windowInvalid} />
					</Field>
					<Field label={ti('gpuReservation.end')} for="gpu-resident-end" required>
						<DateTimePicker id="gpu-resident-end" value={endsLocal} min={startsLocal} max={endMax} onchange={(value) => (endsLocal = value)} ariaLabel={ti('gpuReservation.end')} ariaDescribedby={windowInvalid ? 'gpu-resident-window-error' : undefined} invalid={windowInvalid} />
					</Field>
				</div>
				{#if windowInvalid}<p id="gpu-resident-window-error" role="alert" class="text-sm text-state-danger-text">{ti('gpuReservation.durationError')}</p>{/if}
				{#if error}<Alert tone="danger">{error}</Alert>{/if}
				<Button type="submit" disabled={!canSubmit} ariaBusy={saving}>{editing ? ti('gpuReservation.save') : ti('gpuReservation.reserve')}</Button>
			</form>
		{/if}
	</section>
{/if}
