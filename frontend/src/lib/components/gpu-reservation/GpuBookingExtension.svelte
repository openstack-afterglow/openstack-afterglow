<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { apiMut } from '$lib/api/mutations';
	import { Alert, Button, Field } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { auth } from '$lib/stores/auth';
	import type { GpuReservation, ReservationExtension, ReservationExtensionOptions } from '$lib/types/gpuReservation';
	import { reservationErrorCodeText, reservationErrorText, withLocalizedReservationErrors } from '$lib/utils/gpuReservationErrors';
	import { RESERVATION_STEP_MS, extensionChoices, extensionEnd, floorToStep, snapLocalToStep } from '$lib/utils/gpuReservationWindow';
	import { toLocalDateTime } from '$lib/utils/instanceUsage';

	let { reservation, now = Date.now(), open = false, onextended }: {
		/** The caller's own active booking. */
		reservation: GpuReservation;
		now?: number;
		/** Show the choices at once, for people who came here to extend. */
		open?: boolean;
		onextended?: () => void | Promise<void>;
	} = $props();

	const POLL_MS = 5000;
	const id = $props.id();
	const path = $derived(`/api/v1/gpu-reservations/${encodeURIComponent(reservation.reservation_id)}/extension`);
	let expanded = $state(untrack(() => open));
	let options = $state.raw<ReservationExtensionOptions | null>(null);
	let loadError = $state('');
	let refusal = $state('');
	let saving = $state(false);
	/** The new end that is chosen, in local time. */
	let chosen = $state('');
	/** What the server said last; the reservation of the page may be older. */
	let answer = $state.raw<{ end: string; extension: ReservationExtension | null } | null>(null);
	let heading = $state<HTMLElement>();

	const format = $derived(new Intl.DateTimeFormat(intlLocale(), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }));
	const time = (value: string | number): string => format.format(new Date(value));
	const end = $derived(answer && Date.parse(answer.end) > Date.parse(reservation.ends_at) ? answer.end : reservation.ends_at);
	const extension = $derived(answer ? answer.extension : reservation.extension ?? null);
	const waiting = $derived(extension?.state === 'pending');
	const target = $derived(options ? extensionEnd(chosen, options) : null);
	const reason = $derived(options?.limit ? t(`extend.limit.${options.limit}`, { hours: options.max_hours }) : '');

	$effect(() => {
		if (expanded) void untrack(load);
	});
	// The worker confirms an extension within seconds; an instance that cannot be reached takes longer.
	$effect(() => {
		if (!waiting) return;
		const timer = setInterval(() => void check(), POLL_MS);
		return () => clearInterval(timer);
	});

	async function read(): Promise<ReservationExtensionOptions | null> {
		const { token, projectId } = $auth;
		if (!token || !projectId) return null;
		const next = await api.get<ReservationExtensionOptions>(path, token, projectId, { refresh: true });
		answer = { end: next.ends_at, extension: next.extension };
		return next;
	}

	async function load(): Promise<void> {
		loadError = '';
		try {
			options = await read();
			const first = options && extensionChoices(options)[0];
			chosen = first ? toLocalDateTime(new Date(first.end).toISOString()) : '';
		} catch (caught) {
			loadError = reservationErrorText(caught, t('extend.loadFailed'));
		}
	}

	async function check(): Promise<void> {
		try {
			await read();
			if (!waiting) await onextended?.();
		} catch {
			// The state shown stays the last one that is known; the next check follows.
		}
	}

	async function submit(): Promise<void> {
		const { token, projectId } = $auth;
		if (!token || !projectId || saving || target === null) return;
		// The same end again after a lost reply changes nothing more.
		const ends_at = new Date(target).toISOString();
		saving = true;
		refusal = '';
		try {
			const row = await apiMut(t('extend.action'), () => withLocalizedReservationErrors(
				() => api.post<GpuReservation>(path, { ends_at }, token, projectId),
			), { successMessage: null });
			answer = { end: row.ends_at, extension: row.extension ?? null };
			expanded = false;
			heading?.focus();
			await onextended?.();
		} catch (caught) {
			refusal = reservationErrorText(caught, t('error.generic'));
			const kept = chosen;
			await load();
			if (options?.extendable) chosen = kept;
		} finally {
			saving = false;
		}
	}
</script>

<div class="mt-3 min-w-0 space-y-3" data-tour="gpu-booking-extend">
	<p bind:this={heading} tabindex="-1" role="status" class="text-sm text-ink-1 empty:hidden focus:outline-none">
		{#if waiting && reservation.mode !== 'resident'}{t('extend.pendingRecord', { time: time(end) })}
		{:else if waiting && extension}{Date.parse(extension.access_until) > now
			? t('extend.pending', { time: time(end), until: time(extension.access_until) })
			: t('extend.pendingClosed', { time: time(end) })}
		{:else if extension}{t('extend.done', { time: time(end) })}{/if}
	</p>
	{#if !expanded}
		<Button variant="secondary" ariaExpanded={false} onclick={() => { refusal = ''; options = null; expanded = true; }}>{t('extend.action')}</Button>
	{:else}
		<section aria-labelledby={`${id}-title`} aria-busy={saving} class="min-w-0 space-y-3 rounded-md border border-line p-3">
			<h4 id={`${id}-title`} class="font-medium text-ink-0">{t('extend.title')}</h4>
			{#if loadError}
				<Alert tone="danger">
					{loadError}
					{#snippet actions()}<Button variant="secondary" size="sm" onclick={() => void load()}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
				</Alert>
			{:else if !options}
				<LoadingState variant="section" />
			{:else}
				<dl class="grid gap-x-3 gap-y-1 text-sm sm:grid-cols-[10rem_minmax(0,1fr)]">
					<dt class="text-ink-2">{t('extend.currentEnd')}</dt>
					<dd class="tabular-nums text-ink-0">{time(options.ends_at)}</dd>
					{#if options.extendable}
						<dt class="text-ink-2">{t('extend.latestEnd')}</dt>
						<dd class="text-ink-0"><span class="tabular-nums">{time(options.latest_ends_at)}</span>{#if reason}<br /><span class="text-ink-2">{reason}</span>{/if}</dd>
					{/if}
				</dl>
				{#if refusal}<Alert tone="danger">{refusal}</Alert>{/if}
				{#if !options.extendable}
					<p class="text-sm text-ink-1">{t('extend.impossible')} {reason || (options.blocked_code && reservationErrorCodeText(options.blocked_code)) || ''}</p>
				{:else}
					<div class="flex flex-wrap items-center gap-2" role="group" aria-label={t('extend.choices')}>
						{#each extensionChoices(options) as choice (choice.end)}
							{@const local = toLocalDateTime(new Date(choice.end).toISOString())}
							<Button variant="secondary" size="sm" ariaPressed={chosen === local} disabled={saving} onclick={() => (chosen = local)}>{choice.hours ? `+${t('reserve.hours', { hours: choice.hours })}` : t('extend.latest')}</Button>
						{/each}
					</div>
					<Field label={t('extend.newEnd')} for={`${id}-end`} error={target === null ? t('extend.invalid', { time: time(options.latest_ends_at) }) : undefined}>
						<input id={`${id}-end`} type="datetime-local" class="extension-end" bind:value={chosen} disabled={saving} aria-invalid={target === null}
							step={RESERVATION_STEP_MS / 1000} min={toLocalDateTime(new Date(floorToStep(Date.parse(options.ends_at))).toISOString())} max={toLocalDateTime(options.latest_ends_at)}
							onblur={() => (chosen = snapLocalToStep(chosen))}
							onkeydown={(event) => { if (event.key === 'Enter') { event.preventDefault(); void submit(); } }} />
					</Field>
				{/if}
			{/if}
			<div class="flex flex-wrap justify-end gap-2">
				<Button variant="secondary" size="sm" disabled={saving} onclick={() => (expanded = false)}>{t('access.close')}</Button>
				{#if options?.extendable}<Button size="sm" disabled={saving || target === null} ariaBusy={saving} onclick={() => void submit()}>{target === null ? t('extend.action') : t('extend.submit', { time: time(target) })}</Button>{/if}
			</div>
		</section>
	{/if}
</div>

<style>
	.extension-end {
		width: 100%;
		min-width: 0;
		min-height: var(--control-touch-height);
		padding: 0.375rem 0.75rem;
		border: 1px solid var(--color-line-2);
		border-radius: var(--radius-md);
		background: var(--color-surface-input);
		color: var(--color-ink-0);
		font-size: var(--type-body);
	}
	.extension-end:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}
</style>
