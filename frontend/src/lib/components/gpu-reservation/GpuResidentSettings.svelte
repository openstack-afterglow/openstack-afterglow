<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, Card, Field, PageHeader, PageShell, TextInput } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import { t as tr } from '$lib/i18n/ns/gpu-reservation';
	import { t as ti } from '$lib/i18n/ns/instance';
	import { auth, authReady } from '$lib/stores/auth';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import type { ResidentSettings } from '$lib/types/gpuReservation';
	import { reservationErrorText } from '$lib/utils/gpuReservationErrors';
	import { createPrivateViewScope } from '$lib/utils/privateViewScope';
	import { residentDetailHref } from './residentDetailLink';
	import ExternalServerReboot from './ExternalServerReboot.svelte';
	import ReservationGuestTools from './ReservationGuestTools.svelte';
	import ResidentPowerAction from './ResidentPowerAction.svelte';
	import ResidentResourceLimits from './ResidentResourceLimits.svelte';

	let { residentId }: { residentId: string } = $props();
	const scope = createPrivateViewScope();
	const fieldId = $props.id();
	const base = $derived(`/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(residentId)}`);
	let resident = $state.raw<ResidentSettings | null>(null);
	let request = $state.raw<AbortController | null>(null);
	let reload = $state(0);
	let failed = $state(false);
	let name = $state('');
	let saving = $state(false);
	let error = $state('');

	$effect(() => {
		void $scope;
		void reload;
		const path = `${base}/settings`;
		const { token, projectId } = untrack(() => $auth);
		resident = null;
		request = null;
		failed = false;
		saving = false;
		error = '';
		if (!$authReady || !token || !projectId || !residentId) return;
		const controller = new AbortController();
		request = controller;
		void api.get<ResidentSettings>(path, token, projectId, { signal: controller.signal, refresh: true }).then((row) => {
			if (controller.signal.aborted) return;
			resident = row;
			name = row.name;
		}).catch(() => { if (!controller.signal.aborted) failed = true; });
		return () => controller.abort();
	});

	async function save(setting: 'display-name' | 'gpu-device-limit') {
		const controller = request;
		const before = resident;
		const owner = $scope;
		const path = `${base}/${setting}`;
		if (!before || !controller || saving) return;
		const current = () => !controller.signal.aborted && owner === $scope;
		const enabled = !before.gpu_device_limit_enabled;
		const displayName = name;
		saving = true;
		error = '';
		try {
			if (setting === 'gpu-device-limit' && enabled && !await confirmDialog(t('deviceLimit.confirmEnable'), {
				confirmLabel: t('deviceLimit.turnOn'),
			})) return;
			const { token, projectId } = $auth;
			if (!current() || !token || !projectId) return;
			const body = setting === 'display-name' ? { name: displayName }
				: enabled ? { enabled, confirm_active_bookings: true } : { enabled };
			const result = await api.put<{ name?: string; gpu_device_limit_enabled?: boolean }>(path, body, token, projectId);
			if (!current() || !resident) return;
			if (setting === 'display-name' && result.name !== undefined) {
				resident = { ...resident, name: result.name };
				name = result.name;
			} else if (setting === 'gpu-device-limit') {
				resident = { ...resident, gpu_device_limit_enabled: result.gpu_device_limit_enabled };
			}
		} catch (caught) {
			if (current()) error = reservationErrorText(caught, setting === 'display-name' ? tr('error.generic') : t('deviceLimit.saveError'));
		} finally {
			if (current()) saving = false;
		}
	}
</script>

<svelte:head><title>{t('settings.title')}{resident ? ` · ${resident.name}` : ''}</title></svelte:head>

<PageShell class="space-y-5">
	<PageHeader breadcrumb={ti('gpuReservation.breadcrumb')} title={t('settings.title')} subtitle={resident?.name} class="[overflow-wrap:anywhere]">
		{#snippet actions()}
			<Button href="/dashboard/compute/gpu-reservations?tab=manage" variant="secondary" size="sm">{t('detail.back')}</Button>
			{#if resident}<Button href={residentDetailHref(residentId)} variant="secondary" size="sm">{t('detail.title')}</Button>{/if}
		{/snippet}
	</PageHeader>
	{#if failed}
		<Alert tone="warning">{t('settings.unavailable')}
			{#snippet actions()}<Button variant="secondary" onclick={() => { reload += 1; }}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
		</Alert>
	{:else if resident && $auth.token && $auth.projectId}
		{#if error}<Alert tone="danger">{error}</Alert>{/if}
		{#key request}
			{#if resident.reboot_allowed !== null && resident.management === 'external'}
				<ExternalServerReboot {residentId} name={resident.name} allowed={resident.reboot_allowed}
					token={$auth.token} projectId={$auth.projectId} onchanged={(next) => {
						if (resident) resident = { ...resident, reboot_allowed: next };
					}} />
			{/if}
			<Card surface="base">
				<form class="space-y-3" onsubmit={(event) => { event.preventDefault(); void save('display-name'); }}>
					<Field label={tr('resident.name')} for={fieldId} required help={tr('resident.nameHint', { count: name.length, max: 63 })}>
						<TextInput id={fieldId} bind:value={name} maxlength={63} required disabled={saving} />
					</Field>
					<Button type="submit" disabled={saving || !name.trim() || name === resident.name}>{tr('resident.rename')}</Button>
				</form>
			</Card>
			<Card surface="base">
				<ResidentPowerAction {resident} onchanged={(power) => { if (resident) resident = { ...resident, power }; }} />
				{#if resident.power?.mode === 'on_demand'}<p class="mt-2 text-sm text-ink-2">{t('power.gpuHeld')}</p>{/if}
			</Card>
			<Card surface="base">
				<div class="flex flex-wrap items-center justify-between gap-3">
					<h2 class="text-lg font-semibold text-ink-0">{t('deviceLimit.title')}</h2>
					<Button variant="secondary" disabled={saving} onclick={() => save('gpu-device-limit')}>
						{resident.gpu_device_limit_enabled ? t('deviceLimit.turnOff') : t('deviceLimit.turnOn')}
					</Button>
				</div>
				<p class="mt-2 text-sm text-ink-2">{t('deviceLimit.help')}</p>
			</Card>
			{#if resident.resource_limits}
				<ResidentResourceLimits {residentId} limits={resident.resource_limits} status={resident.resource_limit_status}
					onchanged={(limits) => {
						// What the guest said before belongs to the previous setting.
						if (resident) resident = { ...resident, resource_limits: limits, resource_limit_status: undefined };
					}} />
			{/if}
			<Card surface="base"><dl><ReservationGuestTools tools={resident.guest_tools ?? { state: 'unknown', retry_at: null }} /></dl></Card>
		{/key}
	{:else}
		<LoadingState variant="section" />
	{/if}
</PageShell>
