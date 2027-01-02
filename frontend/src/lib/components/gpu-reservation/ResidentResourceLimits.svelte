<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, Card, Field, TextInput } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import { auth } from '$lib/stores/auth';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import type { ResidentResourceLimits, ResidentSettings } from '$lib/types/gpuReservation';
	import { reservationErrorText } from '$lib/utils/gpuReservationErrors';
	import { createPrivateViewScope } from '$lib/utils/privateViewScope';

	interface Props {
		residentId: string;
		limits: ResidentResourceLimits;
		status?: ResidentSettings['resource_limit_status'];
		onchanged: (limits: ResidentResourceLimits) => void;
	}
	let { residentId, limits, status, onchanged }: Props = $props();
	const scope = createPrivateViewScope();
	const id = $props.id();
	let cpu = $state(untrack(() => String(limits.cpu_percent)));
	let memory = $state(untrack(() => String(limits.memory_percent)));
	let tasks = $state(untrack(() => String(limits.tasks_per_gpu)));
	let saving = $state(false);
	let error = $state('');

	const whole = (value: string) => (/^\d{1,5}$/.test(value.trim()) ? Number(value) : NaN);
	const wanted = $derived({ cpu_percent: whole(cpu), memory_percent: whole(memory), tasks_per_gpu: whole(tasks) });
	const valid = $derived(
		[wanted.cpu_percent, wanted.memory_percent].every((value) => value === 0 || (value >= 10 && value <= 100))
		&& (wanted.tasks_per_gpu === 0 || (wanted.tasks_per_gpu >= 512 && wanted.tasks_per_gpu <= 99_999))
		&& Object.values(wanted).some((value) => value > 0),
	);
	const changed = $derived(wanted.cpu_percent !== limits.cpu_percent || wanted.memory_percent !== limits.memory_percent
		|| wanted.tasks_per_gpu !== limits.tasks_per_gpu);

	async function save(enabled: boolean) {
		if (saving || (enabled && !valid)) return;
		const owner = $scope;
		// Turning off keeps the stored values, whatever is typed.
		const next: ResidentResourceLimits = enabled ? { enabled, ...wanted } : { ...limits, enabled };
		saving = true;
		error = '';
		try {
			if (enabled && !await confirmDialog(t('resourceLimit.confirm'), {
				confirmLabel: limits.enabled ? t('resourceLimit.save') : t('resourceLimit.turnOn'),
			})) return;
			const { token, projectId } = $auth;
			if (owner !== $scope || !token || !projectId) return;
			const result = await api.put<{ resource_limits: ResidentResourceLimits }>(
				`/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(residentId)}/resource-limits`,
				enabled ? { ...next, confirm_active_bookings: true } : next, token, projectId,
			);
			if (owner === $scope) onchanged(result.resource_limits);
		} catch (caught) {
			if (owner === $scope) error = reservationErrorText(caught, t('resourceLimit.saveError'));
		} finally {
			if (owner === $scope) saving = false;
		}
	}
</script>

<Card surface="base">
	<form class="space-y-3" onsubmit={(event) => { event.preventDefault(); void save(true); }}>
		<h2 class="text-lg font-semibold text-ink-0">{t('resourceLimit.title')}</h2>
		<p class="text-sm text-ink-2">{t('resourceLimit.help')} {t('resourceLimit.disk')}</p>
		<p class="text-sm text-ink-1" role="status">
			{#if !limits.enabled}{t('resourceLimit.disabled')}
			{:else if !status}{t('resourceLimit.unknown')}
			{:else if status.active === 0}{t('resourceLimit.statusNone')}
			{:else}{t('resourceLimit.status', { enforced: status.enforced, active: status.active })}
				{#if status.reasons.length}<code>{status.reasons.join(', ')}</code>{/if}
			{/if}
		</p>
		{#if error}<Alert tone="danger">{error}</Alert>{/if}
		<div class="grid gap-3 sm:grid-cols-3">
			<Field label={t('resourceLimit.cpu')} for={`${id}-cpu`} help={t('resourceLimit.hint')}>
				<TextInput id={`${id}-cpu`} bind:value={cpu} inputmode="numeric" maxlength={3} disabled={saving} />
			</Field>
			<Field label={t('resourceLimit.memory')} for={`${id}-memory`} help={t('resourceLimit.hint')}>
				<TextInput id={`${id}-memory`} bind:value={memory} inputmode="numeric" maxlength={3} disabled={saving} />
			</Field>
			<Field label={t('resourceLimit.tasks')} for={`${id}-tasks`} help={t('resourceLimit.hint')}>
				<TextInput id={`${id}-tasks`} bind:value={tasks} inputmode="numeric" maxlength={5} disabled={saving} />
			</Field>
		</div>
		{#if !valid}<p class="text-sm text-[var(--color-state-warning-text)]" role="alert">{t('resourceLimit.invalid')}</p>{/if}
		<div class="flex flex-wrap gap-2">
			<Button type="submit" disabled={saving || !valid || (limits.enabled && !changed)}>
				{limits.enabled ? t('resourceLimit.save') : t('resourceLimit.turnOn')}
			</Button>
			{#if limits.enabled}
				<Button variant="secondary" disabled={saving} onclick={() => save(false)}>{t('resourceLimit.turnOff')}</Button>
			{/if}
		</div>
	</form>
</Card>
