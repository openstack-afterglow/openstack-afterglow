<script lang="ts">
	import { Alert, Button, Pill } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { t as ti } from '$lib/i18n/ns/instance';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import type { GpuReservation } from '$lib/types/gpuReservation';

	interface Props {
		reservation: GpuReservation;
		laneName?: string | null;
		statusLabel: (status: string) => string;
		onclose: () => void;
		onopeninstance?: (instanceId: string) => void;
	}

	let { reservation, laneName = null, statusLabel, onclose, onopeninstance }: Props = $props();

	let copyState = $state<'idle' | 'copied' | 'failed'>('idle');
	let copyTimer: ReturnType<typeof setTimeout> | undefined;

	const format = (value: string) => new Intl.DateTimeFormat(intlLocale(), {
		month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
	}).format(new Date(value));
	const ended = $derived(Date.parse(reservation.ends_at) <= Date.now());
	const started = $derived(Date.parse(reservation.starts_at) <= Date.now());
	const access = $derived(reservation.access);
	const phase = $derived.by(() => {
		if (reservation.status === 'completed' || (reservation.status === 'active' && ended)) return 'ended';
		if (reservation.status === 'active') return 'active';
		if (reservation.status === 'waiting_capacity' && started) return 'waiting';
		return 'scheduled';
	});
	const tone = $derived(reservation.status === 'active' ? 'success' : reservation.status === 'failed' ? 'danger' : 'neutral');

	// A new selection must never inherit another reservation's copy confirmation.
	$effect(() => {
		reservation.reservation_id;
		copyState = 'idle';
	});

	async function copyCommand(): Promise<void> {
		if (!access?.command) return;
		clearTimeout(copyTimer);
		try {
			await navigator.clipboard.writeText(access.command);
			copyState = 'copied';
		} catch {
			copyState = 'failed';
		}
		copyTimer = setTimeout(() => (copyState = 'idle'), 4000);
	}
</script>

<section aria-labelledby="gpu-access-title" class="min-w-0 rounded-lg border border-line bg-surface-base p-4 md:p-6">
	<div class="flex flex-wrap items-start justify-between gap-3">
		<div class="min-w-0">
			<h2 id="gpu-access-title" tabindex="-1" class="text-lg font-semibold text-ink-0 outline-none focus-visible:underline">{t('access.title')}</h2>
			<div class="mt-2 flex flex-wrap items-center gap-2">
				<Pill {tone}>{statusLabel(reservation.status)}</Pill>
				<span class="font-medium text-ink-0">{reservation.gpu_profile} ×{reservation.gpu_count}</span>
				{#if laneName}<span class="text-sm text-ink-2">{laneName}</span>{/if}
			</div>
			<p class="mt-2 text-sm tabular-nums text-ink-2">{format(reservation.starts_at)} – {format(reservation.ends_at)}</p>
		</div>
		<Button variant="subtle" onclick={onclose}>{t('access.close')}</Button>
	</div>

	{#if !reservation.can_manage}
		<p class="mt-4 text-sm text-ink-2">{t('access.otherUser')}</p>
	{:else if access?.command}
		<div class="mt-4 space-y-3">
			<div>
				<p class="mb-1 text-sm font-medium text-ink-1">{t('access.command')}</p>
				<div class="flex flex-col gap-2 sm:flex-row sm:items-stretch">
					<code class="min-w-0 flex-1 select-all overflow-x-auto whitespace-nowrap rounded-md border border-line bg-surface-sunken px-3 py-2 font-mono text-sm text-ink-0">{access.command}</code>
					<Button variant="secondary" onclick={() => void copyCommand()}>{t('access.copy')}</Button>
				</div>
				<p class="mt-1 min-h-5 text-sm text-ink-2" role="status" aria-live="polite">
					{#if copyState === 'copied'}{t('access.copied')}{:else if copyState === 'failed'}{t('access.copyFailed')}{/if}
				</p>
			</div>
			<dl class="grid gap-3 text-sm sm:grid-cols-2">
				<div><dt class="text-ink-2">{t('access.account')}</dt><dd class="font-mono text-ink-0">{access.user}</dd></div>
				<div><dt class="text-ink-2">{t('access.host')}</dt><dd class="font-mono text-ink-0">{access.host}</dd></div>
			</dl>
			<p class="text-sm text-ink-2">
				{#if phase === 'ended'}{t('access.ended')}
				{:else if phase === 'active'}{t('access.active')}
				{:else if phase === 'waiting'}{t('access.waiting')}
				{:else}{t('access.scheduled')}{/if}
			</p>
			{#if reservation.mode === 'on_demand'}<p class="text-sm text-ink-2">{t('access.onDemand')}</p>{/if}
		</div>
	{:else if reservation.status === 'failed' || reservation.status === 'cancelled'}
		<p class="mt-4 text-sm text-ink-2">{statusLabel(reservation.status)}</p>
	{:else}
		<Alert tone="info" class="mt-4">{t('access.noHost')}</Alert>
	{/if}

	{#if reservation.can_manage && reservation.instance_id && reservation.mode === 'on_demand' && onopeninstance}
		<div class="mt-4">
			<Button variant="secondary" onclick={() => onopeninstance?.(reservation.instance_id!)}>{ti('gpuReservation.openInstance')}</Button>
		</div>
	{/if}
</section>
