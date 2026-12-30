<script lang="ts">
	import { bookingGpuLabels } from '$lib/utils/gpuTimeline';
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, Card, PageHeader, PageShell, Pill } from '$lib/components/ui';
	import SessionEndStatus from './SessionEndStatus.svelte';
	import GpuSpec from './GpuSpec.svelte';
	import ResidentGraphs from './ResidentGraphs.svelte';
	import ExternalServerCheck from './ExternalServerCheck.svelte';
	import ExternalServerMonitoring from './ExternalServerMonitoring.svelte';
	import PackageInventory from './packages/PackageInventory.svelte';
	import ResidentDisconnectStatus from './ResidentDisconnectStatus.svelte';
	import ResidentLeave from './ResidentLeave.svelte';
	import ResidentProtection from './ResidentProtection.svelte';
	import ResidentResize from './ResidentResize.svelte';
	import ResidentVolumeLoans from './ResidentVolumeLoans.svelte';
	import ResidentSharedVolumes from './ResidentSharedVolumes.svelte';
	import ResidentVolumes from './ResidentVolumes.svelte';
	import ReservationGuestTools from './ReservationGuestTools.svelte';
	import { residentDetailHref, residentSettingsHref } from './residentDetailLink';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import ResidentPowerAction from './ResidentPowerAction.svelte';
	import type { ResidentPower } from '$lib/types/gpuReservation';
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

	let { residentId, inPanel = false, onpowerchanged }: { residentId: string; inPanel?: boolean; onpowerchanged?: () => void } = $props();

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
	/** A manager can still read how the management of a resident that is gone ended. */
	let manages = $state(false);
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

	function powerChanged(power: ResidentPower) {
		if (details) details = { ...details, resident: { ...details.resident, power } };
		onpowerchanged?.();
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
			manages = settings.can_manage;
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
			{#if details?.canManage && resident && resident.status !== 'removing'}
				<Button variant="secondary" href={residentSettingsHref(resident.resident_id)}>{t('settings.title')}</Button>
			{/if}
			{#if details?.canManage && sameProject && resident?.instance_id}
				<Button href={`/dashboard/compute/instances/${encodeURIComponent(resident.instance_id)}`}>{t('detail.instance')}</Button>
			{/if}
		{/snippet}
	</PageHeader>
	{#if loadState === 'loading'}
		<LoadingState variant="section" />
	{:else if loadState === 'error'}
		<Alert tone="danger">
			{ti('gpuReservation.loadError')}
			{#snippet actions()}<Button variant="secondary" onclick={() => { reload += 1; }}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
		</Alert>
	{:else if loadState === 'missing'}
		<Alert tone="warning">{t('detail.notFound')}</Alert>
		{#if manages && $auth.token && $auth.projectId}{#key $scope}<ResidentDisconnectStatus {residentId} token={$auth.token} projectId={$auth.projectId} />{/key}{/if}
	{:else if details && resident}
		{@const disk = resident.boot_volume_size_gb ?? details.flavor?.disk}
		{@const leaving = resident.status === 'disconnecting'}
		{#if leaving && details.canManage && $auth.token && $auth.projectId}
			{#key $scope}<ResidentDisconnectStatus {residentId} management={resident.management} token={$auth.token} projectId={$auth.projectId} onended={() => { reload += 1; }} />{/key}
		{/if}
		{#if details.canManage && !leaving}
			<Card surface="base" class="space-y-2">
				<ResidentPowerAction {resident} onchanged={powerChanged} />
				{#if resident.power?.mode === 'on_demand'}<p class="text-sm text-ink-2">{t('power.gpuHeld')}</p>{/if}
				{#if resident.power?.failed}<Alert tone="danger">{t('power.failed')}</Alert>
				{:else if resident.power?.state === 'starting'}<Alert tone="info">{t('power.starting')}</Alert>
				{:else if resident.power?.mode === 'on_demand' && resident.power.kept_on}<Alert tone="warning">{resident.power.kept_on === 'guest_busy' ? t('power.guestBusy') : resident.power.kept_on === 'usage_unknown' || resident.power.kept_on === 'stop_failed' ? t('power.unknown') : t('power.workBusy')}</Alert>{/if}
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
		{#if $auth.token && $auth.projectId}
			{#key $scope}
				<ResidentGraphs {resident} token={$auth.token} projectId={$auth.projectId} />
				{#if details.canManage && resident.external && !leaving}
					<ExternalServerMonitoring residentId={resident.resident_id} status={resident.status}
						monitoring={resident.external.monitoring} removalError={resident.last_error_code} token={$auth.token} projectId={$auth.projectId} />
					<ExternalServerCheck residentId={resident.resident_id} token={$auth.token} projectId={$auth.projectId} onchanged={() => { reload += 1; }} />
				{/if}
				{#if !leaving}
					<PackageInventory residentId={resident.resident_id} token={$auth.token} projectId={$auth.projectId} />
				{/if}
				{#if details.canManage && !leaving && residentCan(resident, 'resize')}
					<ResidentResize residentId={resident.resident_id} token={$auth.token} projectId={$auth.projectId} onchanged={() => { reload += 1; }} />
					<ResidentProtection residentId={resident.resident_id} token={$auth.token} projectId={$auth.projectId} />
				{/if}
				{#if !leaving && residentCan(resident, 'volumes')}
					<ResidentVolumes residentId={resident.resident_id} token={$auth.token} projectId={$auth.projectId} />
					<ResidentVolumeLoans residentId={resident.resident_id} token={$auth.token} projectId={$auth.projectId}
						instanceProjectId={resident.project_id} projects={$auth.availableProjects} />
					<ResidentSharedVolumes residentId={resident.resident_id} token={$auth.token} projectId={$auth.projectId} />
				{:else if !leaving}
					<p class="text-sm text-ink-2">{t('shared.external')}
						<a class="text-accent underline" href="/services/shared-storage/concepts#unsupported">{t('shared.learn')}</a></p>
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
		{#if details.canManage && $auth.token && $auth.projectId}{#key $scope}<ResidentLeave {resident} projects={$auth.availableProjects} onchanged={() => { reload += 1; }} />{/key}{/if}
	{/if}
</PageShell>

{#snippet summaryRow(label: string, value: string | null | undefined)}
	<div class="min-w-0">
		<dt class="text-sm text-ink-2">{label}</dt>
		<dd class="break-words">{value ?? '—'}</dd>
	</div>
{/snippet}
