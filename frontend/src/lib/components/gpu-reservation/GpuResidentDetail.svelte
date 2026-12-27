<script lang="ts">
	import { bookingGpuLabels } from '$lib/utils/gpuTimeline';
	import { onDestroy, untrack } from 'svelte';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, Card, Field, PageHeader, PageShell, Pill, TextInput } from '$lib/components/ui';
	import SessionEndStatus from './SessionEndStatus.svelte';
	import GpuSpec from './GpuSpec.svelte';
	import ResidentGraphs from './ResidentGraphs.svelte';
	import ExternalServerCheck from './ExternalServerCheck.svelte';
	import ExternalServerReboot from './ExternalServerReboot.svelte';
	import ResidentProtection from './ResidentProtection.svelte';
	import ResidentResize from './ResidentResize.svelte';
	import ResidentVolumeLoans from './ResidentVolumeLoans.svelte';
	import ResidentSharedVolumes from './ResidentSharedVolumes.svelte';
	import ResidentVolumes from './ResidentVolumes.svelte';
	import ReservationGuestTools from './ReservationGuestTools.svelte';
	import { residentDetailHref } from './residentDetailLink';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { reservationErrorText } from '$lib/utils/gpuReservationErrors';
	import ResidentPowerChoice from './ResidentPowerChoice.svelte';
	import type { GpuReservationMode, ResidentPower } from '$lib/types/gpuReservation';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t as te } from '$lib/i18n/ns/gpu-external';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import { t as tr } from '$lib/i18n/ns/gpu-reservation';
	import { t as ti } from '$lib/i18n/ns/instance';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { auth, authReady } from '$lib/stores/auth';
	import type { ImageInfo } from '$lib/types/compute';
	import type { FlavorOption } from '$lib/types/flavor';
	import type { GpuReservation, GpuReservationSettings, ResidentInstance } from '$lib/types/gpuReservation';
	import type { NetworkInfo } from '$lib/types/networks';
	import { MAX_HORIZON_MS, statusHoldsResidentWindow } from '$lib/utils/gpuReservationWindow';
	import { createPrivateViewScope } from '$lib/utils/privateViewScope';
	import { bookingResizeNotice, reservationStatusLabel, residentErrorText, residentAddress, residentShownStatus, residentStatusLabel } from '$lib/utils/residentStatus';
	import { residentCan } from '$lib/utils/residentGpu';
	import { residentOriginLabel } from '$lib/utils/residentState';

	let { residentId, inPanel = false, onrenamed }: { residentId: string; inPanel?: boolean; onrenamed?: () => void } = $props();

	interface Details {
		resident: ResidentInstance;
		canManage: boolean;
		flavor: FlavorOption | undefined;
		image: string | null | undefined;
		network: string | null | undefined;
		bookings: GpuReservation[];
	}

	const scope = createPrivateViewScope();
	let details = $state.raw<Details | null>(null);
	let loadState = $state<'loading' | 'error' | 'missing' | 'ready'>('loading');
	let reload = $state(0);
	let limitBusy = $state(false);
	let limitError = $state(false);

	let destroyed = false;
	onDestroy(() => { destroyed = true; });

	const renameId = $props.id();
	let editingName = $state(false);
	let displayName = $state('');
	let renameBusy = $state(false);
	let renameError = $state('');

	async function saveName(event: SubmitEvent) {
		event.preventDefault();
		const { token, projectId } = $auth;
		const view = $scope;
		const id = residentId;
		if (!token || !projectId || !details?.canManage || renameBusy) return;
		const current = () => !destroyed && $scope === view && residentId === id;
		renameBusy = true;
		renameError = '';
		try {
			const result = await api.put<{ name: string }>(`/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(id)}/display-name`, { name: displayName }, token, projectId);
			if (!current()) return;
			if (details) details = { ...details, resident: { ...details.resident, name: result.name } };
			editingName = false;
			onrenamed?.();
		} catch (error) {
			if (current()) renameError = reservationErrorText(error, ti('gpuReservation.loadError'));
		} finally {
			if (current()) renameBusy = false;
		}
	}

	$effect(() => {
		$scope;
		residentId;
		editingName = false;
		renameBusy = false;
		renameError = '';
	});

	async function setLimit(id: string, enabled: boolean) {
		const { token, projectId } = $auth;
		const view = $scope;
		const target = details;
		const isCurrent = () => !destroyed && $scope === view && residentId === id && details === target;
		if (!token || !projectId || !target?.canManage || limitBusy) return;
		limitBusy = true;
		limitError = false;
		try {
			if (enabled && !await confirmDialog(t('deviceLimit.confirmEnable'), {
				confirmLabel: t('deviceLimit.turnOn'),
			})) return;
			if (!isCurrent()) return;
			await api.put(`/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(id)}/gpu-device-limit`,
				enabled ? { enabled, confirm_active_bookings: true } : { enabled }, token, projectId);
			if (isCurrent()) reload += 1;
		} catch {
			if (isCurrent()) limitError = true;
		} finally {
			limitBusy = false;
		}
	}

	const resident = $derived(details?.resident);
	const projectId = $derived(resident?.project_id);
	const sameProject = $derived(Boolean(projectId && projectId === $auth.projectId));
	const projectName = $derived(sameProject && $auth.projectName
		? $auth.projectName : $auth.availableProjects.find(project => project.id === projectId)?.name ?? projectId);
	const number = $derived(new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 3 }));
	const date = $derived(new Intl.DateTimeFormat(intlLocale(), {
		year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
	}));

	$effect(() => {
		void $scope;
		void reload;
		const id = residentId;
		const ready = $authReady;
		const { token, projectId } = untrack(() => $auth);
		loadState = 'loading';
		details = null;
		if (!ready || !token || !projectId || !id) return;
		const request = new AbortController();
		void load(id, token, projectId, request.signal);
		return () => request.abort();
	});

	let powerSaving = $state(false);
	let powerError = $state('');
	/** A refused change leaves the clicked radio checked; drawing the choice again shows the stored mode. */
	let powerChoice = $state(0);
	async function changePowerMode(mode: GpuReservationMode) {
		const row = resident;
		const { token, projectId } = $auth;
		if (!row?.capabilities?.power || !details?.canManage || !token || !projectId || powerSaving || mode === (row.power?.mode ?? 'resident')) return;
		if (mode === 'on_demand' && !(await confirmDialog(`${t('power.confirm')} ${t('power.gpuHeld')}`))) {
			powerChoice += 1;
			return;
		}
		if ($auth.projectId !== projectId || $auth.token !== token || resident?.resident_id !== row.resident_id) return;
		powerSaving = true;
		powerError = '';
		try {
			await api.put<ResidentPower>(`/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(row.resident_id)}/power`, { mode, confirm_shutdown: mode === 'on_demand' }, token, projectId);
			reload += 1;
		} catch (error) {
			powerChoice += 1;
			powerError = reservationErrorText(error, tr('error.generic'));
		} finally {
			powerSaving = false;
		}
	}

	async function loadBookings(id: string, token: string, projectId: string, signal: AbortSignal, manager: boolean): Promise<GpuReservation[]> {
		const now = Date.now();
		// The API returns overlapping windows, so a booking that began before now is included.
		const params = new URLSearchParams({
			from: new Date(now - (manager ? 7 * 86_400_000 : 0)).toISOString(),
			resident_id: id,
			to: new Date(now + MAX_HORIZON_MS).toISOString(),
		});
		if (manager) params.set('include_session_end_reports', 'true');
		const bookings: GpuReservation[] = [];
		while (!signal.aborted) {
			const result = await api.get<{ items: GpuReservation[]; next_cursor: string | null }>(
				`/api/v1/gpu-reservations?${params}`, token, projectId, { signal, refresh: true },
			);
			for (const row of result.items) {
				if (row.mode === 'resident' && row.resident_id === id && (
					(Date.parse(row.ends_at) > now && statusHoldsResidentWindow(row.status))
					|| (manager && row.session_end_status)
				)) bookings.push(row);
			}
			if (!result.next_cursor) break;
			params.set('cursor', result.next_cursor);
		}
		return bookings;
	}

	async function load(id: string, token: string, projectId: string, signal: AbortSignal): Promise<void> {
		const options = { signal, refresh: true };
		try {
			const settings = await api.get<GpuReservationSettings>('/api/v1/gpu-reservations/settings', token, projectId, options);
			if (signal.aborted) return;
			const resident = settings.resident_instances.find(row => row.resident_id === id);
			if (!resident) {
				loadState = 'missing';
				return;
			}
			const resolveNames = settings.can_manage && resident.project_id === projectId;
			const [bookings, flavor, image, network] = await Promise.all([
				loadBookings(id, token, projectId, signal, settings.can_manage),
				resolveNames && resident.flavor_id ? api.get<FlavorOption[]>('/api/v1/flavors', token, projectId, options)
					.then(rows => rows.find(row => row.id === resident.flavor_id)).catch(() => undefined) : undefined,
				resolveNames && resident.image_id ? api.get<ImageInfo[]>('/api/v1/images', token, projectId, options)
					.then(rows => rows.find(row => row.id === resident.image_id)?.name).catch(() => undefined) : undefined,
				resolveNames && resident.network_id ? api.get<NetworkInfo[]>('/api/v1/networks', token, projectId, options)
					.then(rows => rows.find(row => row.id === resident.network_id)?.name).catch(() => undefined) : undefined,
			]);
			if (signal.aborted) return;
			details = { resident, canManage: settings.can_manage, bookings, flavor, image: image || resident.image_id, network: network || resident.network_id };
			loadState = 'ready';
		} catch {
			if (!signal.aborted) loadState = 'error';
		}
	}
</script>

<svelte:head>
	{#if !inPanel}<title>{resident ? `${resident.name} · ${t('detail.title')}` : t('detail.title')}</title>{/if}
</svelte:head>

<PageShell class="space-y-5">
	{#if !inPanel}
		<Button href="/dashboard/compute/gpu-reservations" variant="secondary" size="sm">{t('detail.back')}</Button>
	{/if}
	<PageHeader breadcrumb={ti('gpuReservation.breadcrumb')} title={resident?.name ?? t('detail.title')} class={inPanel ? "pr-12 [overflow-wrap:anywhere]" : "[overflow-wrap:anywhere]"}>
		{#snippet actions()}
			{#if inPanel}<Button href={residentDetailHref(residentId)} variant="secondary" size="sm">{t('detail.openPage')}</Button>{/if}
			{#if resident}
				{#if resident.management}<Pill tone="neutral">{residentOriginLabel(resident.management)}</Pill>{/if}
				<Pill tone={resident.ready ? 'success' : residentShownStatus(resident) === 'error' ? 'danger' : 'neutral'}>{residentStatusLabel(residentShownStatus(resident))}</Pill>
			{/if}
			{#if details?.canManage && resident && resident.status !== 'removing' && !editingName}
				<Button variant="secondary" onclick={() => { displayName = resident!.name; renameError = ''; editingName = true; }}>{tr('resident.rename')}</Button>
			{/if}
			{#if details?.canManage && sameProject && resident?.instance_id}
				<Button href={`/dashboard/compute/instances/${encodeURIComponent(resident.instance_id)}`}>{t('detail.instance')}</Button>
			{/if}
		{/snippet}
	</PageHeader>
	{#if editingName && details?.canManage}
		<form class="space-y-3 rounded-lg border border-line p-4" onsubmit={saveName}>
			<Field label={tr('resident.name')} for={renameId} required help={tr('resident.nameHint', { count: displayName.length, max: 63 })}>
				<TextInput id={renameId} name="name" bind:value={displayName} maxlength={63} required disabled={renameBusy} />
			</Field>
			{#if renameError}<Alert tone="danger">{renameError}</Alert>{/if}
			<div class="flex flex-wrap gap-2">
				<Button type="submit" disabled={renameBusy || !displayName.trim()}>{tc('actions.confirm')}</Button>
				<Button variant="secondary" disabled={renameBusy} onclick={() => { editingName = false; }}>{tc('actions.cancel')}</Button>
			</div>
		</form>
	{/if}
	{#if loadState === 'loading'}
		<LoadingState variant="section" />
	{:else if loadState === 'error'}
		<Alert tone="danger">
			{ti('gpuReservation.loadError')}
			{#snippet actions()}<Button variant="secondary" onclick={() => { reload += 1; }}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
		</Alert>
	{:else if loadState === 'missing'}
		<Alert tone="warning">{t('detail.notFound')}</Alert>
	{:else if details && resident}
		{@const disk = resident.boot_volume_size_gb ?? details.flavor?.disk}
		{#if resident.power}
			<Card surface="base">
				{#if details.canManage && resident.capabilities?.power}
					{#key powerChoice}<ResidentPowerChoice mode={resident.power.mode} onselect={changePowerMode} locked={powerSaving} />{/key}
				{:else if resident.capabilities?.power === false}
					<p class="text-sm text-ink-2">{t('power.unsupported')}</p>
				{/if}
				{#if resident.power.mode === 'on_demand'}<p class="mt-2 text-sm text-ink-2">{t('power.gpuHeld')}</p>{/if}
				{#if resident.power.failed}<Alert tone="danger">{t('power.failed')}</Alert>
				{:else if resident.power.state === 'starting'}<Alert tone="info">{t('power.starting')}</Alert>
				{:else if resident.power.kept_on}<Alert tone="warning">{resident.power.kept_on === 'guest_busy' ? t('power.guestBusy') : resident.power.kept_on === 'usage_unknown' || resident.power.kept_on === 'stop_failed' ? t('power.unknown') : t('power.workBusy')}</Alert>{/if}
				{#if powerError}<Alert tone="danger">{powerError}</Alert>{/if}
			</Card>
		{/if}
		{#if resident.architecture === 'arm64'}<Alert tone="warning">{te('hardware.armWarning')}</Alert>{/if}
		<Card surface="base">
			<dl class="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
				<div class="min-w-0">
					<dt class="text-sm text-ink-2">{ti('gpuReservation.profile')}</dt>
					<dd class="mt-1"><GpuSpec row={resident} /></dd>
				</div>
				{@render summaryRow(t('cpu.model'), resident.cpu?.model ?? tc('quota.unknown'))}
				{@render summaryRow(t('cpu.cores'), resident.cpu?.cores != null ? number.format(resident.cpu.cores) : tc('quota.unknown'))}
				{#if resident.guest_tools}<ReservationGuestTools tools={resident.guest_tools} />{/if}
				{#if details.canManage}
					{@render summaryRow(t('column.project'), projectName)}
					{#if resident.management === 'linked' && resident.instance_name}
						{@render summaryRow(t('management.instance'), resident.instance_name)}
					{/if}
					{#if resident.ssh_user}{@render summaryRow(t('management.sshUser'), resident.ssh_user)}{/if}
					{#if resident.external}
						{@render summaryRow(te('os'), resident.external.os)}
						{@render summaryRow(te('address'), resident.external.address)}
						{@render summaryRow(te('port'), String(resident.external.ssh_port))}
						{@render summaryRow(te('hostKey'), resident.external.host_key_fingerprint)}
					{:else}
						<div class="min-w-0">
							<dt class="text-sm text-ink-2">{t('column.spec')}</dt>
							{#if details.flavor}
								<dd>{t('row.cpu', { value: number.format(details.flavor.vcpus) })} · {t('row.ram', { value: number.format(details.flavor.ram / 1024) })}</dd>
							{:else if resident.flavor_id}
								<dd class="break-words">{resident.flavor_id}</dd>
							{/if}
							{#if disk != null}<dd>{t('row.disk', { value: number.format(disk) })}</dd>
							{:else if !details.flavor && !resident.flavor_id}<dd>—</dd>{/if}
						</div>
						{@render summaryRow(t('column.image'), details.image)}
						{@render summaryRow(t('column.network'), details.network)}
						{@render summaryRow(tr('resident.floatingIp'), residentAddress(resident))}
					{/if}
					{#if resident.last_error_code}
						{@render summaryRow(t('management.error'), residentErrorText(resident.last_error_code))}
					{/if}
				{/if}
			</dl>
			{#if details.canManage && projectName && !sameProject}
				<p class="mt-4 break-words text-sm text-ink-2">{t('detail.projectMismatch', { project: projectName })}</p>
			{/if}
		</Card>
		{#if details.canManage && resident.gpu_device_limit_enabled !== undefined}
			<Card surface="base">
				<div class="flex flex-wrap items-center justify-between gap-3">
					<h2 class="text-lg font-semibold text-ink-0">{t('deviceLimit.title')}</h2>
					<Button variant="secondary" disabled={limitBusy} onclick={() => setLimit(resident.resident_id, !resident.gpu_device_limit_enabled)}>
						{resident.gpu_device_limit_enabled ? t('deviceLimit.turnOff') : t('deviceLimit.turnOn')}
					</Button>
				</div>
				<p class="mt-2 text-sm text-ink-2">{t('deviceLimit.help')}</p>
				{#if limitError}<Alert tone="danger" class="mt-2">{t('deviceLimit.saveError')}</Alert>{/if}
			</Card>
		{/if}
		{#if $auth.token && $auth.projectId}
			{#key $scope}
				<ResidentGraphs {resident} token={$auth.token} projectId={$auth.projectId} />
				{#if details.canManage && resident.external}
					<ExternalServerCheck residentId={resident.resident_id} token={$auth.token} projectId={$auth.projectId} onchanged={() => { reload += 1; }} />
					<ExternalServerReboot residentId={resident.resident_id} name={resident.name} allowed={resident.external.reboot_allowed === true}
						token={$auth.token} projectId={$auth.projectId} onchanged={() => { reload += 1; }} />
				{/if}
				{#if details.canManage && residentCan(resident, 'resize')}
					<ResidentResize residentId={resident.resident_id} token={$auth.token} projectId={$auth.projectId} onchanged={() => { reload += 1; }} />
					<ResidentProtection residentId={resident.resident_id} token={$auth.token} projectId={$auth.projectId} />
				{/if}
				{#if residentCan(resident, 'volumes')}
					<ResidentVolumes residentId={resident.resident_id} token={$auth.token} projectId={$auth.projectId} />
					<ResidentVolumeLoans residentId={resident.resident_id} token={$auth.token} projectId={$auth.projectId}
						instanceProjectId={resident.project_id} projects={$auth.availableProjects} />
					<ResidentSharedVolumes residentId={resident.resident_id} token={$auth.token} projectId={$auth.projectId} />
				{/if}
			{/key}
		{/if}
		<section aria-labelledby="resident-bookings-title">
			<Card surface="base">
				<h2 id="resident-bookings-title" class="mb-2 text-lg font-semibold text-ink-0">{t('detail.bookings')}</h2>
				{#if details.bookings.length}
					<ul class="divide-y divide-line" role="list">
						{#each details.bookings as booking (booking.reservation_id)}
							<li class="min-w-0 space-y-1 py-3">
								<div class="flex flex-wrap items-center gap-2">
									{#if booking.booked_by}<p class="min-w-0 break-words font-medium text-ink-0">{booking.booked_by}</p>{/if}
									<Pill tone={booking.status === 'active' ? 'success' : 'neutral'}>{reservationStatusLabel(booking.status)}</Pill>
								</div>
								<p class="text-sm text-ink-2"><time datetime={booking.starts_at}>{date.format(new Date(booking.starts_at))}</time> – <time datetime={booking.ends_at}>{date.format(new Date(booking.ends_at))}</time></p>
								{#if booking.gpu_count > 1}<p class="text-sm text-ink-2">{bookingGpuLabels(booking)}</p>{/if}
								{#if bookingResizeNotice(booking)}<Alert tone="warning">{bookingResizeNotice(booking)}</Alert>{/if}
								<SessionEndStatus status={booking.session_end_status} report={details.canManage ? booking.session_end_report : null} />
								{#if booking.note}<p class="whitespace-pre-wrap break-words text-sm text-ink-2">{booking.note}</p>{/if}
							</li>
						{/each}
					</ul>
				{:else}
					<p class="text-sm text-ink-2">{t('detail.emptyBookings')}</p>
				{/if}
			</Card>
		</section>
	{/if}
</PageShell>

{#snippet summaryRow(label: string, value: string | null | undefined)}
	<div class="min-w-0">
		<dt class="text-sm text-ink-2">{label}</dt>
		<dd class="break-words">{value ?? '—'}</dd>
	</div>
{/snippet}
