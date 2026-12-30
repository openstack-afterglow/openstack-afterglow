<script lang="ts">
	import SessionEndStatus from './SessionEndStatus.svelte';
	import { gpuLabel } from '$lib/utils/residentGpu';
	import { onDestroy } from 'svelte';
	import { Alert, Button, Pill } from '$lib/components/ui';
	import { t as to } from '$lib/i18n/ns/gpu-operations';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { t as residentText } from '$lib/i18n/ns/gpu-resident';
	import { t as ti } from '$lib/i18n/ns/instance';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { canWrite } from '$lib/stores/auth';
	import type { GpuReservation } from '$lib/types/gpuReservation';
	import { reservationErrorCodeText } from '$lib/utils/gpuReservationErrors';
	import { canExtend, sshPort } from '$lib/utils/gpuReservationWindow';
	import { bookingResizeNotice } from '$lib/utils/residentStatus';
	import GpuBookingExtension from './GpuBookingExtension.svelte';

	interface Props {
		reservation: GpuReservation;
		statusLabel: (status: string) => string;
		onclose?: () => void;
		now?: number;
		embedded?: boolean;
		onopeninstance?: (instanceId: string) => void;
		onopenkeys?: () => void;
		/** Set when this booking is only reachable through the VPN. */
		onopenvpn?: () => void;
		/** Set where the booking can be extended; called when its end or the state of an extension changed. */
		onextended?: () => void | Promise<void>;
		/** Open the choices for an extension at once. */
		extending?: boolean;
		/** Name shown in the one-line summary of the instance where nothing around the panel says it. */
		instanceName?: string;
	}

	let { reservation, statusLabel, onclose, onopeninstance, onopenkeys, onopenvpn, onextended, extending = false, instanceName, now = Date.now(), embedded = false }: Props = $props();

	const titleId = $props.id();
	let copyState = $state<'idle' | 'copied' | 'failed'>('idle');
	let copyTimer: ReturnType<typeof setTimeout> | undefined;
	let copyAttempt = 0;
	onDestroy(() => { clearTimeout(copyTimer); copyAttempt += 1; });

	const format = $derived(new Intl.DateTimeFormat(intlLocale(), {
		month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
	}));
	const loginWindow = $derived(reservation.login_window);
	const loginConfirmed = $derived(loginWindow?.starts_at && loginWindow.ends_at && Date.parse(loginWindow.ends_at) > now);
	const access = $derived(loginWindow?.ends_at && Date.parse(loginWindow.ends_at) <= now && reservation.access
		? { ...reservation.access, command: null, user: null } : reservation.access);
	const phase = $derived.by(() => {
		if (reservation.status === 'failed') return 'terminal';
		// Only a booking that had started is still shown after it was cancelled, and that ends it like any other.
		if (reservation.status === 'completed' || reservation.status === 'cancelled' || Date.parse(reservation.ends_at) <= now) return 'ended';
		if (Date.parse(reservation.starts_at) > now) return 'scheduled';
		if (reservation.status === 'active') return 'active';
		return 'waiting';
	});
	const limit = $derived(phase === 'active' && reservation.mode === 'resident' ? reservation.gpu_device_limit : undefined);
	const limitRecent = $derived(Boolean(limit?.observed_at && now - Date.parse(limit.observed_at) <= 300_000));
	// Only a restriction that should hold and does not is worth a line outside of the collapsed details.
	const limitWarning = $derived(limitRecent && limit?.state === 'not_enforced' && limit.reason !== 'disabled');
	const resources = $derived(phase === 'active' && reservation.mode === 'resident' ? reservation.resource_limit : undefined);
	const resourcesRecent = $derived(Boolean(resources?.observed_at && now - Date.parse(resources.observed_at) <= 300_000));
	const resourceWarning = $derived(resourcesRecent && resources?.state === 'not_enforced' && resources.reason !== 'disabled');
	const resourceNumber = $derived(new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 1 }));
	const resizeNotice = $derived(phase === 'ended' || phase === 'terminal' ? undefined : bookingResizeNotice(reservation));
	const login = $derived(reservation.ssh_access);
	// Nothing is opened while the booked GitHub account has no keys that work.
	const githubProblem = $derived(phase === 'waiting' && reservation.last_error_code?.startsWith('gpu_ssh_key_github_')
		? reservationErrorCodeText(reservation.last_error_code) : undefined);
	// The booked GPUs could not be named for the session, so the booking is not opened or keeps what it had.
	const gpuProblem = $derived((phase === 'waiting' || phase === 'active') && reservation.last_error_code?.startsWith('gpu_resident_gpu_')
		? reservationErrorCodeText(reservation.last_error_code) : undefined);
	// Only a booking of some of the GPUs sets a selection in the session.
	const gpuSelection = $derived((phase === 'scheduled' || phase === 'active') && reservation.mode === 'resident' && Boolean(reservation.gpu_indices?.length));
	const phaseLabel = $derived(
		reservation.status === 'cancelled' ? statusLabel(reservation.status)
			: phase === 'ended' ? t('access.phaseEnded')
			: phase === 'scheduled' ? t('access.phaseScheduled')
			: phase === 'active' ? t('access.phaseActive')
			: statusLabel(reservation.status),
	);

	$effect(() => {
		reservation.reservation_id;
		copyState = 'idle';
		clearTimeout(copyTimer);
		copyAttempt += 1;
	});

	async function copy(text: string, event: MouseEvent): Promise<void> {
		const attempt = ++copyAttempt;
		clearTimeout(copyTimer);
		try {
			if (window.isSecureContext && navigator.clipboard) {
				await navigator.clipboard.writeText(text);
			} else {
				const button = event.currentTarget as HTMLButtonElement;
				const field = document.createElement('textarea');
				field.value = text;
				field.readOnly = true;
				field.tabIndex = -1;
				field.className = 'fixed inset-0 size-px opacity-0 pointer-events-none';
				// Keep the clipboard selection inside the existing modal focus boundary.
				(button.closest('[role="dialog"]') ?? document.body).append(field);
				try {
					field.select();
					if (!document.execCommand('copy')) throw new Error('Clipboard refused the copy');
				} finally {
					field.remove();
					button.focus({ preventScroll: true });
				}
			}
			if (attempt === copyAttempt) copyState = 'copied';
		} catch {
			if (attempt === copyAttempt) copyState = 'failed';
		}
		if (attempt === copyAttempt) copyTimer = setTimeout(() => (copyState = 'idle'), 4000);
	}
</script>

{#snippet row(label: string, value: string | null | undefined, copyLabel?: string)}
	<div class="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 border-b border-line py-2 last:border-0 sm:grid-cols-[8rem_minmax(0,1fr)_auto]">
		<dt class="col-span-2 text-sm text-ink-2 sm:col-span-1">{label}</dt>
		<dd class={copyLabel ? 'min-w-0' : 'col-span-2 min-w-0 sm:col-span-2'}>
			{#if value}<code class="select-all break-all font-mono text-sm text-ink-0">{value}</code>
			{:else}<span class="text-sm text-ink-2">{t('access.notReported')}</span>{/if}
		</dd>
		{#if value && copyLabel}
			<dd><Button size="sm" variant="secondary" onclick={(event) => void copy(value, event)}>{copyLabel}</Button></dd>
		{/if}
	</div>
{/snippet}

{#snippet deviceLimit()}
	{#if phase === 'active' && reservation.mode === 'resident'}
		<p class="mt-2 text-sm {limitRecent && limit?.state === 'enforced' ? 'text-ink-2' : 'text-[var(--color-state-warning-text)]'}">
			{#if !limitRecent || limit?.state === 'unknown'}
				{residentText('deviceLimit.unknown')}
			{:else if limit?.state === 'enforced'}
				{residentText('deviceLimit.enforced')}
			{:else if limit?.reason === 'disabled'}
				{residentText('deviceLimit.disabled')}
			{:else}
				{residentText('deviceLimit.notEnforced')}
				{#if limit?.reason === 'outside'}{residentText('deviceLimit.outside')}{/if}
				{#if limit?.ways.length}<span>({limit.ways.join(', ')})</span>{/if}
			{/if}
		</p>
	{/if}
{/snippet}

{#snippet resourceLimit()}
	{#if resources}
		<p class="mt-2 text-sm {resourceWarning ? 'text-[var(--color-state-warning-text)]' : 'text-ink-2'}">
			{#if !resourcesRecent || resources.state === 'unknown'}
				{residentText('resourceLimit.unknown')}
			{:else if resources.reason === 'disabled'}
				{residentText('resourceLimit.disabled')}
			{:else}
				{residentText(resources.state === 'enforced' ? 'resourceLimit.enforced' : 'resourceLimit.notEnforced')}
				{#if resources.reason === 'memory'}{residentText('resourceLimit.memoryInUse')}
				{:else if resources.reason}<code>{[resources.reason, ...resources.ways].join(', ')}</code>{/if}
				<span class="block">{residentText('resourceLimit.values', {
					cpu: resources.cpu_percent === null ? residentText('resourceLimit.unlimited') : resourceNumber.format(resources.cpu_percent / 100),
					memory: resources.memory_mib === null ? residentText('resourceLimit.unlimited') : `${resourceNumber.format(resources.memory_mib / 1024)} GiB`,
					tasks: resources.tasks === null ? residentText('resourceLimit.unlimited') : resourceNumber.format(resources.tasks),
				})}</span>
			{/if}
		</p>
	{/if}
{/snippet}

{#if reservation.can_manage}
	<section aria-labelledby={titleId} class={embedded ? 'min-w-0 border-t border-line pt-4' : 'min-w-0 rounded-lg border border-line bg-surface-base p-4 md:p-6'}>
		<div class="flex flex-wrap items-center gap-2">
			<svelte:element this={embedded ? 'h3' : 'h2'} id={titleId} class="font-semibold text-ink-0">{t('access.title')}</svelte:element>
			<Pill tone={phase === 'active' ? 'success' : reservation.status === 'failed' ? 'danger' : 'neutral'}>{phaseLabel}</Pill>
			{#if onclose}<Button variant="subtle" class="ms-auto" onclick={onclose}>{t('access.close')}</Button>{/if}
		</div>
		{#if !embedded}
			<p class="mt-2 text-sm text-ink-2 [overflow-wrap:anywhere]">{instanceName ? `${instanceName} · ` : ''}{gpuLabel(reservation)}</p>
		{/if}
		{#if loginWindow?.phase === 'post' && loginConfirmed && loginWindow.ends_at}
			<Alert tone="info" class="mt-2">{t('loginWindow.after', { time: format.format(new Date(loginWindow.ends_at)) })}</Alert>
		{:else if loginWindow && loginConfirmed && loginWindow.starts_at && loginWindow.ends_at}
			<p class="mt-2 text-sm text-ink-2">{t('loginWindow.range', { start: format.format(new Date(loginWindow.starts_at)), end: format.format(new Date(loginWindow.ends_at)) })}</p>
			{#if loginWindow.phase === 'pre'}<p class="text-sm text-ink-2">{t('loginWindow.reconnect', { start: format.format(new Date(reservation.starts_at)), end: format.format(new Date(reservation.ends_at)) })}</p>{/if}
		{:else if loginWindow && phase === 'scheduled' && loginWindow.requested_start !== reservation.starts_at}
			<p class="mt-2 text-sm text-ink-2">{t('loginWindow.pending', { time: format.format(new Date(loginWindow.requested_start)) })}</p>
		{:else if phase === 'scheduled'}
			<p class="mt-2 text-sm text-ink-2">{t('access.from', { time: format.format(new Date(reservation.starts_at)) })}</p>
		{:else if phase === 'active' || phase === 'ended'}
			<p class="mt-2 text-sm text-ink-2">{t('access.until', { time: format.format(new Date(reservation.ends_at)) })}</p>
		{/if}
		{#if loginWindow && phase === 'scheduled' && reservation.last_error_code?.includes('pre_access')}
			<Alert tone="warning">{t('loginWindow.blocked')}{#if loginWindow.pre_limit?.reason} <code>{loginWindow.pre_limit.reason}</code>{/if}</Alert>
		{/if}
		{#if reservation.session_end_status !== 'login_open'}<SessionEndStatus status={reservation.session_end_status} />{/if}
		{#if limitWarning}{@render deviceLimit()}{/if}
		{#if resourceWarning}{@render resourceLimit()}{/if}
		{#if onextended && $canWrite && canExtend(reservation, now)}
			{#key reservation.reservation_id}<GpuBookingExtension {reservation} {now} open={extending} {onextended} />{/key}
		{/if}
		{#if access || embedded}
			<dl class="mt-3 rounded-md border border-line bg-surface-sunken px-3">
				{@render row(t('access.command'), access?.command, t('access.copy'))}
				{@render row(t('access.account'), access?.user, t('access.copyAccount'))}
				{@render row(access?.host && access.host === access.internal_ip ? 'IP' : t('access.externalIp'), access?.host)}
				{@render row(t('access.port'), access?.command ? sshPort(access.command) : undefined)}
			</dl>
			{#if access?.user || access?.command}
				<p class="mt-1 min-h-5 text-sm text-ink-2" role="status">
					{#if copyState === 'copied'}{t('access.copied')}{:else if copyState === 'failed'}{t('access.copyFailed')}{/if}
				</p>
			{/if}
		{/if}
		{#if reservation.status === 'failed'}
			<Alert tone="warning" class="mt-2">{t('access.failed')}</Alert>
		{:else if resizeNotice}
			<Alert tone="warning" class="mt-2">{resizeNotice}</Alert>
		{:else if githubProblem}
			<Alert tone="warning" class="mt-2">{t('github.waiting', { reason: githubProblem })}</Alert>
		{:else if gpuProblem}
			<Alert tone="warning" class="mt-2">{gpuProblem}</Alert>
		{:else if phase === 'waiting'}
			<p class="mt-2 text-sm text-ink-2">{t('access.waiting')}</p>
		{/if}
		{#if gpuSelection}<p class="mt-2 text-sm text-ink-2">{t('access.gpuSelection')}</p>{/if}
		{#if phase !== 'terminal' && !access?.host}<Alert tone="info" class="mt-2">{t('access.noHost')}</Alert>{/if}
		{#if onopenvpn && phase !== 'terminal' && (phase !== 'ended' || (loginWindow?.phase === 'post' && loginConfirmed))}
			<Alert tone="info" class="mt-2">
				{to('vpn.thisBooking')}
				{#snippet actions()}<Button variant="secondary" size="sm" onclick={onopenvpn}>{to('vpn.open')}</Button>{/snippet}
			</Alert>
		{/if}
		<details class="mt-2">
			<summary class="flex min-h-11 w-fit cursor-pointer items-center gap-2 text-sm font-medium text-accent before:content-['▸'] [[open]>&]:before:content-['▾']">{t('access.more')}</summary>
			<div class="space-y-2 text-sm text-ink-2">
				{#if phase !== 'terminal' && phase !== 'waiting'}
					<p>{t(phase === 'scheduled' ? 'access.scheduled' : phase === 'active' ? 'access.active' : reservation.mode === 'resident' ? 'access.residentEnded' : 'access.ended')}
						{#if reservation.mode === 'resident' && phase !== 'ended'}{t('reserve.residentRules')}{/if}
					</p>
				{/if}
				{#if reservation.mode === 'resident' && access?.user}<p>{t('access.accountHelp')}</p>{/if}
				{#if reservation.mode === 'on_demand' && access}<p>{t('access.onDemand')}</p>{/if}
				{#if !limitWarning}{@render deviceLimit()}{/if}
				{#if !resourceWarning}{@render resourceLimit()}{/if}
				{#if access || embedded}
					<dl>
						<div class="grid gap-x-3 gap-y-1 border-b border-line py-2 sm:grid-cols-[8rem_1fr]">
							<dt>{ti('gpuReservation.sshKey')}</dt>
							<dd class="flex flex-wrap items-center justify-between gap-2 text-ink-0">
								<div class="min-w-0 flex-1">
									<span>{login?.method === 'github' ? `GitHub @${login.github_login}` : reservation.instance_request?.key_name ?? t('access.registeredKey')}</span>
									{#if login?.keys.length}
										<ul class="mt-1 max-h-32 overflow-auto">
											{#each login.keys as key (key.fingerprint)}<li><code class="break-all font-mono text-xs text-ink-2">{key.key_type} {key.fingerprint}</code></li>{/each}
										</ul>
									{/if}
									{#if login?.skipped?.length}<p class="mt-1 text-xs text-ink-2">{t('github.skipped', { types: login.skipped.join(', ') })}</p>{/if}
									{#if login?.source === 'fallback'}<p class="mt-1 text-xs text-ink-2">{t('github.fallback')}</p>{/if}
								</div>
								{#if onopenkeys}<Button variant="secondary" size="sm" onclick={onopenkeys}>{t('keys.manage')}</Button>{/if}
							</dd>
						</div>
						{@render row(t('access.internalIp'), access?.internal_ip)}
					</dl>
				{/if}
			</div>
		</details>
		{#if reservation.instance_id && reservation.mode === 'on_demand' && onopeninstance}
			<Button variant="secondary" class="mt-3" onclick={() => onopeninstance?.(reservation.instance_id!)}>{ti('gpuReservation.openInstance')}</Button>
		{/if}
	</section>
{/if}
