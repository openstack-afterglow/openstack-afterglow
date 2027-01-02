<script lang="ts">
	import { onDestroy } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import { t as tr } from '$lib/i18n/ns/gpu-reservation';
	import { auth } from '$lib/stores/auth';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import type { ResidentInstance, ResidentPower } from '$lib/types/gpuReservation';
	import { reservationErrorText } from '$lib/utils/gpuReservationErrors';
	import { createPrivateViewScope } from '$lib/utils/privateViewScope';

	let { resident, disabled = false, onchanged }: {
		resident: Pick<ResidentInstance, 'resident_id' | 'name' | 'management' | 'capabilities' | 'status' | 'power'>;
		disabled?: boolean;
		onchanged: (power: ResidentPower) => void;
	} = $props();

	const scope = createPrivateViewScope();
	let destroyed = false;
	onDestroy(() => { destroyed = true; });
	let busy = $state(false);
	let error = $state('');
	const mode = $derived(resident.power?.mode ?? 'resident');
	const reason = $derived(
		resident.management === 'external' ? t('power.externalOnly') :
		resident.management === 'linked' ? t('power.linkedOnly') :
		resident.capabilities?.power === false ? t('power.rebootRestricted') :
		resident.status === 'removing' ? t('power.removing') :
		resident.capabilities?.power !== true ? t('power.unavailable') : undefined
	);

	async function changeMode() {
		const id = resident.resident_id;
		const view = $scope;
		const previous = mode;
		const next = previous === 'resident' ? 'on_demand' : 'resident';
		if (disabled || busy || reason || !$auth.token || !$auth.projectId) return;
		const current = () => !destroyed && $scope === view && resident.resident_id === id;
		busy = true;
		error = '';
		try {
			const message = next === 'resident' ? t('power.confirmResident') : `${t('power.confirm')} ${t('power.gpuHeld')}`;
			if (!await confirmDialog(message, { confirmLabel: t('power.change'), confirmVariant: 'primary' })) return;
			const { token, projectId } = $auth;
			if (!current() || disabled || reason || mode !== previous || !token || !projectId) return;
			const result = await api.put<ResidentPower>(`/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(id)}/power`,
				{ mode: next, confirm_shutdown: next === 'on_demand' }, token, projectId);
			if (current()) onchanged(result);
		} catch (caught) {
			if (current()) error = reservationErrorText(caught, tr('error.generic'));
		} finally {
			busy = false;
		}
	}
</script>

<div class="min-w-0 space-y-1">
	<p class="text-xs text-ink-2">{t('power.current', { mode: t(mode === 'resident' ? 'power.resident' : 'power.onDemand') })}</p>
	<Button variant="secondary" size="sm" disabled={disabled || busy || Boolean(reason) || !$auth.token || !$auth.projectId} ariaBusy={busy}
		ariaLabel={`${t('power.change')}: ${resident.name}`} title={reason} onclick={changeMode}>{t('power.change')}</Button>
	{#if reason}<p class="max-w-64 whitespace-normal text-xs text-ink-2">{reason}</p>{/if}
	{#if error}<Alert tone="danger">{error}</Alert>{/if}
</div>
