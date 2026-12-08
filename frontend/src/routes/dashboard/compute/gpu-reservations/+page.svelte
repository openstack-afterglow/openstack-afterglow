<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { api, ApiError } from '$lib/api/client';
	import { apiMut } from '$lib/api/mutations';
	import { Alert, Button, DateTimePicker, Field, PageHeader, PageShell, Pill, SelectInput, TextInput } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/instance';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { auth, canWrite } from '$lib/stores/auth';
	import type { ImageInfo } from '$lib/types/compute';
	import type { FlavorOption } from '$lib/types/flavor';
	import type { Keypair } from '$lib/types/keypair';
	import type { NetworkInfo } from '$lib/types/networks';
	import { fromLocalDateTime, toLocalDateTime } from '$lib/utils/instanceUsage';
	import { consumerFlavorLabel } from '$lib/utils/flavorDisplay';
	import { t as tw } from '$lib/i18n/ns/vm-wizard';
	import { isValidGithubUsername } from '$lib/utils/instanceCreate';

	interface CapacityProfile {
		name: string;
		resource_class: string;
		domain_limit: number;
		project_limit: number;
		domain_in_use: number | null;
		domain_available: number | null;
		project_in_use: number | null;
		project_available: number | null;
		policy_ready: boolean;
	}
	interface CapacitySnapshot {
		domain_id: string;
		control_scope: 'afterglow';
		state: string;
		policy_ready: boolean;
		profiles: CapacityProfile[];
	}
	interface ReservationInstance {
		name: string | null;
		image_id: string;
		flavor_id: string;
		network_id: string | null;
		key_name: string | null;
		github_username: string | null;
		availability_zone?: string | null;
		security_groups?: string[];
		boot_volume_size_gb?: number | null;
	}
	interface GpuReservation {
		reservation_id: string;
		gpu_profile: string;
		gpu_count: number;
		starts_at: string;
		ends_at: string;
		status: string;
		revision: string | null;
		instance_id: string | null;
		instance_request: ReservationInstance | null;
		running_after_end: boolean;
		can_manage: boolean;
	}

	const nextQuarterHour = () => {
		const date = new Date(Date.now() + 60_000);
		date.setSeconds(0, 0);
		date.setMinutes(Math.ceil(date.getMinutes() / 15) * 15);
		return date;
	};
	const firstStart = nextQuarterHour();
	const firstEnd = new Date(firstStart.getTime() + 60 * 60 * 1000);
	const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
	const HISTORY_DAYS = 120;
	const FUTURE_DAYS = 14;
	const BOOKING_WINDOW_DAYS = 30;
	const BOOKING_PAGE_SIZE = 50;

	let capacity = $state<CapacitySnapshot | null>(null);
	let reservations = $state<GpuReservation[]>([]);
	let bookingPage = $state(1);
	let flavors = $state<FlavorOption[]>([]);
	let images = $state<ImageInfo[]>([]);
	let keypairs = $state<Keypair[]>([]);
	let networks = $state<NetworkInfo[]>([]);
	let loading = $state(true);
	let error = $state('');
	let actionError = $state('');
	let saving = $state(false);
	let generation = 0;
	let scopeKey = '';
	let unsubscribeAuth: (() => void) | undefined;
	let dataScope = '';

	let editing = $state<GpuReservation | null>(null);
	let flavorId = $state('');
	let imageId = $state('');
	let networkId = $state('');
	let instanceName = $state('');
	let accessMode = $state<'key' | 'github'>('key');
	let keyName = $state('');
	let githubUsername = $state('');
	let githubError = $state('');
	let startsLocal = $state(toLocalDateTime(firstStart.toISOString()));
	let endsLocal = $state(toLocalDateTime(firstEnd.toISOString()));

	const profileNames = $derived(new Set(
		(capacity?.profiles ?? [])
			.filter((profile) => profile.policy_ready && profile.domain_limit > 0 && (profile.project_limit > 0 || profile.project_limit === -1))
			.map((profile) => profile.name),
	));
	const gpuFlavors = $derived(flavors.filter((flavor) => {
		const aliases = flavor.gpu_primary_aliases ?? [];
		const aliasProfiles = new Set(aliases.map((alias) => alias.profile_name));
		const profileName = aliases[0]?.profile_name;
		return aliasProfiles.size === 1 && typeof profileName === 'string' && profileNames.has(profileName);
	}));
	const bookingPageCount = $derived(Math.max(1, Math.ceil(reservations.length / BOOKING_PAGE_SIZE)));
	const visibleReservations = $derived(reservations.slice(
		(bookingPage - 1) * BOOKING_PAGE_SIZE,
		bookingPage * BOOKING_PAGE_SIZE,
	));
	const startMax = $derived(toLocalDateTime(new Date(Date.now() + 14 * 24 * 60 * 60 * 1000).toISOString()));
	const endMax = $derived.by(() => {
		const start = fromLocalDateTime(startsLocal);
		return start ? toLocalDateTime(new Date(Date.parse(start) + 48 * 60 * 60 * 1000).toISOString()) : undefined;
	});
	const windowInvalid = $derived.by(() => {
		const start = fromLocalDateTime(startsLocal);
		const end = fromLocalDateTime(endsLocal);
		if (!start || !end) return true;
		const startMs = Date.parse(start);
		const endMs = Date.parse(end);
		return startMs < Date.now() || startMs > Date.now() + 14 * 24 * 60 * 60 * 1000
			|| endMs <= startMs || endMs - startMs > 48 * 60 * 60 * 1000;
	});
	const missingAccess = $derived(accessMode === 'key' ? !keyName : !githubUsername.trim());
	const canSubmit = $derived(Boolean($canWrite && !loading && !saving && gpuFlavors.length > 0 && images.length > 0));

	$effect(() => {
		if (accessMode !== 'github') githubError = '';
	});

	function statusLabel(status: string): string {
		switch (status) {
			case 'scheduled': return t('gpuReservation.status.scheduled');
			case 'waiting_capacity': return t('gpuReservation.status.waiting');
			case 'active': return t('gpuReservation.status.active');
			case 'completed': return t('gpuReservation.status.completed');
			case 'cancelled': return t('gpuReservation.status.cancelled');
			case 'failed': return t('gpuReservation.status.failed');
			case 'unknown': return t('gpuReservation.status.unknown');
			case 'reserved': return t('gpuReservation.status.reserved');
			case 'closed': return t('gpuReservation.status.closed');
			default: return t('gpuReservation.status.other');
		}
	}

	function formatDate(value: string): string {
		return new Intl.DateTimeFormat(intlLocale(), {
			year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
		}).format(new Date(value));
	}

	function capacityValue(value: number | null): string {
		return value === -1 ? '∞' : value === null ? '—' : String(value);
	}

	function errorText(value: unknown, fallback: string): string {
		return value instanceof ApiError ? value.message : fallback;
	}

	async function loadAllReservations(token: string, projectId: string, request: number): Promise<GpuReservation[]> {
		const now = Date.now();
		const rangeEnd = now + FUTURE_DAYS * 24 * 60 * 60 * 1000;
		const rangeStart = now - HISTORY_DAYS * 24 * 60 * 60 * 1000;
		const reservationsById = new Map<string, GpuReservation>();
		for (
			let windowStart = rangeStart;
			windowStart < rangeEnd;
			windowStart += BOOKING_WINDOW_DAYS * 24 * 60 * 60 * 1000
		) {
			const windowEnd = Math.min(windowStart + BOOKING_WINDOW_DAYS * 24 * 60 * 60 * 1000, rangeEnd);
			const baseParams = new URLSearchParams({
				from: new Date(windowStart).toISOString(),
				to: new Date(windowEnd).toISOString(),
			});
			let cursor: string | null = null;
			do {
				const pageParams = new URLSearchParams(baseParams);
				if (cursor) pageParams.set('cursor', cursor);
				const page = await api.get<{ items: GpuReservation[]; next_cursor: string | null }>(
					`/api/v1/gpu-reservations?${pageParams.toString()}`,
					token,
					projectId,
				);
				if (request !== generation) return [];
				for (const reservation of page.items) reservationsById.set(reservation.reservation_id, reservation);
				cursor = page.next_cursor;
			} while (cursor);
		}
		return [...reservationsById.values()].sort(
			(left, right) => Date.parse(left.starts_at) - Date.parse(right.starts_at)
				|| left.reservation_id.localeCompare(right.reservation_id),
		);
	}


	async function loadData(): Promise<void> {
		const token = $auth.token;
		const projectId = $auth.projectId;
		const userId = $auth.userId;
		const request = ++generation;
		if (!token || !projectId) {
			dataScope = '';
			capacity = null;
			reservations = [];
			bookingPage = 1;
			flavors = [];
			images = [];
			keypairs = [];
			networks = [];
			editing = null;
			error = '';
			actionError = '';
			loading = false;
			return;
		}
		const nextDataScope = `${userId ?? ''}:${projectId}`;
		if (nextDataScope !== dataScope) {
			dataScope = nextDataScope;
			capacity = null;
			reservations = [];
			bookingPage = 1;
			flavors = [];
			images = [];
			keypairs = [];
			networks = [];
			editing = null;
			flavorId = '';
			imageId = '';
			networkId = '';
			instanceName = '';
			accessMode = 'key';
			keyName = '';
			githubUsername = '';
			error = '';
			actionError = '';
		}
		loading = true;
		error = '';
		try {
			const [nextCapacity, nextReservations, nextFlavors, nextImages, nextKeypairs, nextNetworks] = await Promise.all([
				api.get<CapacitySnapshot>('/api/v1/gpu-reservations/capacity', token, projectId),
				loadAllReservations(token, projectId, request),
				api.get<FlavorOption[]>('/api/v1/flavors', token, projectId, { refresh: true }),
				api.get<ImageInfo[]>('/api/v1/images', token, projectId, { refresh: true }),
				api.get<Keypair[]>('/api/v1/keypairs', token, projectId, { refresh: true }),
				api.get<NetworkInfo[]>('/api/v1/networks', token, projectId, { refresh: true }),
			]);
			if (request !== generation || token !== $auth.token || projectId !== $auth.projectId) return;
			capacity = nextCapacity;
			reservations = nextReservations;
			bookingPage = 1;
			flavors = nextFlavors;
			images = nextImages.filter((image) => image.status.toLowerCase() === 'active');
			keypairs = nextKeypairs;
			networks = nextNetworks.filter((network) => !network.is_external);
			if (!flavorId && gpuFlavors.length) flavorId = gpuFlavors[0].id;
			if (!imageId && images.length) imageId = images[0].id;
			if (!keyName && keypairs.length) keyName = keypairs[0].name;
		} catch (caught) {
			if (request === generation && token === $auth.token && projectId === $auth.projectId) {
				error = errorText(caught, t('gpuReservation.loadError'));
			}
		} finally {
			if (request === generation) loading = false;
		}
	}

	function resetForm(): void {
		editing = null;
		flavorId = gpuFlavors[0]?.id ?? '';
		imageId = images[0]?.id ?? '';
		networkId = '';
		instanceName = '';
		accessMode = keypairs.length ? 'key' : 'github';
		keyName = keypairs[0]?.name ?? '';
		githubUsername = '';
		const start = nextQuarterHour();
		startsLocal = toLocalDateTime(start.toISOString());
		endsLocal = toLocalDateTime(new Date(start.getTime() + 60 * 60 * 1000).toISOString());
	}

	function editReservation(row: GpuReservation): void {
		if (!row.instance_request || !row.revision) return;
		editing = row;
		flavorId = row.instance_request.flavor_id;
		imageId = row.instance_request.image_id;
		networkId = row.instance_request.network_id ?? '';
		instanceName = row.instance_request.name ?? '';
		accessMode = row.instance_request.key_name ? 'key' : 'github';
		keyName = row.instance_request.key_name ?? '';
		githubUsername = row.instance_request.github_username ?? '';
		startsLocal = toLocalDateTime(row.starts_at);
		endsLocal = toLocalDateTime(row.ends_at);
	}

	function buildInstanceRequest(): ReservationInstance {
		return {
			name: instanceName.trim() || null,
			image_id: imageId,
			flavor_id: flavorId,
			network_id: networkId || null,
			key_name: accessMode === 'key' ? keyName || null : null,
			github_username: accessMode === 'github' ? githubUsername.trim() || null : null,
			security_groups: [],
		};
	}

	async function submitReservation(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (!canSubmit) return;
		actionError = '';
		if (accessMode === 'github' && !isValidGithubUsername(githubUsername)) {
			githubError = tw('config.github.usernameInvalid');
			document.getElementById('gpu-reservation-github')?.focus();
			return;
		}
		if (missingAccess) {
			document.querySelector<HTMLInputElement>('input[name="gpu-access"][value="github"]')?.focus();
			return;
		}
		if (windowInvalid) {
			document.getElementById('gpu-reservation-end')?.querySelector<HTMLButtonElement>('[data-day]')?.focus();
			return;
		}
		const startsAt = fromLocalDateTime(startsLocal);
		const endsAt = fromLocalDateTime(endsLocal);
		const token = $auth.token;
		const projectId = $auth.projectId;
		if (!startsAt || !endsAt || !token || !projectId) return;
		saving = true;
		try {
			if (editing) {
				await apiMut(t('gpuReservation.save'), () => api.put(
					`/api/v1/gpu-reservations/${editing!.reservation_id}`,
					{ revision: editing!.revision, starts_at: startsAt, ends_at: endsAt, instance: buildInstanceRequest() },
					token,
					projectId,
				));
			} else {
				const reservationId = crypto.randomUUID();
				await apiMut(t('gpuReservation.reserve'), () => api.post(
					'/api/v1/gpu-reservations',
					{ reservation_id: reservationId, starts_at: startsAt, ends_at: endsAt, instance: buildInstanceRequest() },
					token,
					projectId,
					{ idempotencyKey: reservationId },
				));
			}
			resetForm();
			await loadData();
		} catch (caught) {
			actionError = errorText(caught, t('gpuReservation.actionFailed'));
		} finally {
			saving = false;
		}
	}

	async function updateStatus(row: GpuReservation, action: 'cancel' | 'finish'): Promise<void> {
		const token = $auth.token;
		const projectId = $auth.projectId;
		if (!token || !projectId || !row.can_manage) return;
		actionError = '';
		try {
			await apiMut(action === 'cancel' ? tc('actions.cancel') : t('gpuReservation.finish'), () => api.post(
				`/api/v1/gpu-reservations/${row.reservation_id}/${action}`,
				{},
				token,
				projectId,
			));
			await loadData();
		} catch (caught) {
			actionError = errorText(caught, t('gpuReservation.actionFailed'));
		}
	}

	function openInstance(instanceId: string): void {
		void goto(`/dashboard/compute/instances?instance=${encodeURIComponent(instanceId)}`);
	}

	onMount(() => {
		unsubscribeAuth = auth.subscribe((value) => {
			const nextScope = `${value.userId ?? ''}:${value.projectId ?? ''}:${value.token ?? ''}`;
			if (nextScope === scopeKey) return;
			scopeKey = nextScope;
			void loadData();
		});
	});
	onDestroy(() => {
		generation += 1;
		unsubscribeAuth?.();
	});
</script>

<svelte:head>
	<title>{t('gpuReservation.title')} · Afterglow</title>
</svelte:head>

<PageShell class="space-y-5 pb-24">
	<PageHeader breadcrumb={t('gpuReservation.breadcrumb')} title={t('gpuReservation.title')} />
	<p class="max-w-3xl text-sm leading-relaxed text-ink-2">{t('gpuReservation.intro')}</p>

	{#if error}
		<Alert tone="danger">{error}</Alert>
		<Button variant="secondary" onclick={() => void loadData()}>{tc('autoRefresh.refreshNow')}</Button>
	{/if}
	{#if actionError}<Alert tone="danger">{actionError}</Alert>{/if}

	<section aria-labelledby="gpu-capacity-title" aria-busy={loading} class="min-w-0 rounded-lg border border-line bg-surface-base p-4 md:p-6">
		<h2 id="gpu-capacity-title" class="mb-3 text-lg font-semibold text-ink-0">{t('gpuReservation.capacity')}</h2>
		{#if loading}
			<LoadingState variant="surface" label={tc('state.loading')} />
		{:else if capacity?.profiles.length}
			<ul class="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
				{#each capacity.profiles as profile (profile.resource_class)}
					<li class="min-w-0 rounded-md border border-line p-3">
						<p class="font-medium text-ink-0">{profile.name}</p>
						<p class="mt-1 text-sm text-ink-2">{t('gpuReservation.domainUsage', { used: capacityValue(profile.domain_in_use), limit: capacityValue(profile.domain_limit), available: capacityValue(profile.domain_available) })}</p>
						<p class="text-xs text-ink-2">{t('gpuReservation.projectUsage', { used: capacityValue(profile.project_in_use), limit: capacityValue(profile.project_limit), available: capacityValue(profile.project_available) })}</p>
					</li>
				{/each}
			</ul>
		{:else}
			<p class="text-sm text-ink-2">{t('gpuReservation.noProfiles')}</p>
		{/if}
	</section>

	{#if $canWrite}
		<section aria-labelledby="gpu-booking-title" aria-busy={saving} class="min-w-0 rounded-lg border border-line bg-surface-base p-4 md:p-6">
			<div class="mb-4 flex flex-wrap items-start justify-between gap-3">
				<div>
					<h2 id="gpu-booking-title" class="text-lg font-semibold text-ink-0">{editing ? t('gpuReservation.edit') : t('gpuReservation.reserve')}</h2>
					<p class="mt-1 text-sm text-ink-2">{t('gpuReservation.timezone', { zone: timezone })}</p>
				</div>
				{#if editing}<Button variant="subtle" onclick={resetForm}>{tc('actions.cancel')}</Button>{/if}
			</div>
			<form class="space-y-5" onsubmit={submitReservation}>
				<input type="hidden" name="starts_at" value={fromLocalDateTime(startsLocal) ?? ''} />
				<input type="hidden" name="ends_at" value={fromLocalDateTime(endsLocal) ?? ''} />
				<div class="grid gap-4 md:grid-cols-2">
					<Field label={t('gpuReservation.profile')} for="gpu-reservation-flavor" required>
						<SelectInput id="gpu-reservation-flavor" name="flavor_id" bind:value={flavorId} required disabled={loading || gpuFlavors.length === 0}>
							<option value="">{t('gpuReservation.selectProfile')}</option>
							{#each gpuFlavors as flavor (flavor.id)}
								{@const aliases = flavor.gpu_primary_aliases ?? []}
								{@const profileName = aliases[0]?.profile_name}
								{@const gpuCount = aliases.reduce((count, alias) => count + alias.count, 0)}
								<option value={flavor.id}>{profileName} ×{gpuCount} · {consumerFlavorLabel(flavor)}</option>
							{/each}
						</SelectInput>
					</Field>
					<Field label={t('gpuReservation.image')} for="gpu-reservation-image" required>
						<SelectInput id="gpu-reservation-image" name="image_id" bind:value={imageId} required disabled={loading || images.length === 0}>
							<option value="">{t('gpuReservation.selectImage')}</option>
							{#each images as image (image.id)}<option value={image.id}>{image.name || image.id}</option>{/each}
						</SelectInput>
					</Field>
					<Field label={t('gpuReservation.network')} for="gpu-reservation-network">
						<SelectInput id="gpu-reservation-network" name="network_id" bind:value={networkId} disabled={loading}>
							<option value="">{t('gpuReservation.defaultNetwork')}</option>
							{#each networks as network (network.id)}<option value={network.id}>{network.name || network.id}</option>{/each}
						</SelectInput>
					</Field>
					<Field label={t('gpuReservation.name')} for="gpu-reservation-name">
						<TextInput id="gpu-reservation-name" name="name" bind:value={instanceName} maxlength={64} />
					</Field>
				</div>

				<fieldset class="space-y-3">
					<legend class="mb-2 text-sm font-medium text-ink-1">{t('gpuReservation.accessRequired')}</legend>
					<div class="flex flex-wrap gap-4">
						<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="radio" name="gpu-access" bind:group={accessMode} value="key" onchange={() => githubError = ''} />{t('gpuReservation.sshKey')}</label>
						<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="radio" name="gpu-access" bind:group={accessMode} value="github" onchange={() => githubError = ''} />{t('gpuReservation.github')}</label>
					</div>
					{#if accessMode === 'key'}
						<Field label={t('gpuReservation.sshKey')} for="gpu-reservation-key" required>
							<SelectInput id="gpu-reservation-key" name="key_name" bind:value={keyName} required disabled={loading || keypairs.length === 0}>
								<option value="">{t('gpuReservation.selectKey')}</option>
								{#each keypairs as keypair (keypair.name)}<option value={keypair.name}>{keypair.name}</option>{/each}
							</SelectInput>
						</Field>
					{:else}
						<Field label={t('gpuReservation.github')} for="gpu-reservation-github" required error={githubError}>
							<TextInput id="gpu-reservation-github" name="github_username" bind:value={githubUsername} maxlength={39} autocomplete="off" oninput={() => githubError = ''} required />
						</Field>
					{/if}
				</fieldset>
				{#if missingAccess}<p class="text-sm text-warning">{t('gpuReservation.accessRequired')}</p>{/if}

				<div class="grid gap-5 xl:grid-cols-2">
					<Field label={t('gpuReservation.start')} for="gpu-reservation-start" required>
						<DateTimePicker id="gpu-reservation-start" value={startsLocal} min={toLocalDateTime(new Date().toISOString())} max={startMax} onchange={(value) => startsLocal = value} ariaLabel={t('gpuReservation.start')} ariaDescribedby={windowInvalid ? 'gpu-reservation-window-error' : undefined} invalid={windowInvalid} />
					</Field>
					<Field label={t('gpuReservation.end')} for="gpu-reservation-end" required>
						<DateTimePicker id="gpu-reservation-end" value={endsLocal} min={startsLocal} max={endMax} onchange={(value) => endsLocal = value} ariaLabel={t('gpuReservation.end')} ariaDescribedby={windowInvalid ? 'gpu-reservation-window-error' : undefined} invalid={windowInvalid} />
					</Field>
				</div>
				{#if windowInvalid}<p id="gpu-reservation-window-error" role="alert" class="text-sm text-danger">{t('gpuReservation.durationError')}</p>{/if}
				{#if gpuFlavors.length === 0 && !loading}<Alert tone="warning">{t('gpuReservation.noProfiles')}</Alert>{/if}
				{#if images.length === 0 && !loading}<Alert tone="warning">{t('gpuReservation.noImages')}</Alert>{/if}
				<div class="flex flex-wrap gap-2">
					<Button type="submit" disabled={!canSubmit} ariaBusy={saving}>{editing ? t('gpuReservation.save') : t('gpuReservation.reserve')}</Button>
				</div>
			</form>
		</section>
	{/if}

	<section aria-labelledby="gpu-reservations-title" aria-busy={loading} class="min-w-0 rounded-lg border border-line bg-surface-base p-4 md:p-6">
		<div class="mb-4 flex flex-wrap items-center justify-between gap-3">
			<div>
				<h2 id="gpu-reservations-title" class="text-lg font-semibold text-ink-0">{t('gpuReservation.reservations')}</h2>
				<p class="mt-1 text-sm text-ink-2">{t('gpuReservation.historyWindow')}</p>
			</div>
			<Button variant="subtle" onclick={() => void loadData()} disabled={loading}>{tc('autoRefresh.refreshNow')}</Button>
		</div>
		{#if loading}
			<LoadingState variant="surface" label={tc('state.loading')} />
		{:else if reservations.length === 0}
			<p class="text-sm text-ink-2">{t('gpuReservation.empty')}</p>
		{:else}
			<ul class="space-y-3">
				{#each visibleReservations as row (row.reservation_id)}
					<li class="min-w-0 rounded-md border border-line p-4">
						<div class="flex flex-wrap items-start justify-between gap-3">
							<div class="min-w-0">
								<div class="flex flex-wrap items-center gap-2"><Pill tone={row.status === 'active' ? 'success' : row.status === 'failed' ? 'danger' : 'neutral'}>{statusLabel(row.status)}</Pill><span class="font-medium text-ink-0">{row.gpu_profile} ×{row.gpu_count}</span></div>
								<p class="mt-2 text-sm tabular-nums text-ink-2">{formatDate(row.starts_at)} – {formatDate(row.ends_at)}</p>
								{#if row.instance_request?.name}<p class="mt-1 text-sm text-ink-2">{row.instance_request.name}</p>{/if}
							</div>
							<div class="flex flex-wrap gap-2">
								{#if row.instance_id}<Button variant="secondary" ariaLabel={`${t('gpuReservation.openInstance')} ${row.instance_request?.name ?? row.instance_id}`} onclick={() => openInstance(row.instance_id!)}>{t('gpuReservation.openInstance')}</Button>{/if}
								{#if row.can_manage && ['scheduled', 'waiting_capacity'].includes(row.status)}
									<Button variant="subtle" ariaLabel={`${t('gpuReservation.edit')} ${row.gpu_profile} ${formatDate(row.starts_at)}`} onclick={() => editReservation(row)}>{t('gpuReservation.edit')}</Button>
									<Button variant="danger-outline" ariaLabel={`${tc('actions.cancel')} ${row.gpu_profile} ${formatDate(row.starts_at)}`} onclick={() => void updateStatus(row, 'cancel')}>{tc('actions.cancel')}</Button>
								{:else if row.can_manage && ['active', 'starting'].includes(row.status) && Date.parse(row.starts_at) <= Date.now()}
									<Button variant="danger-outline" ariaLabel={`${t('gpuReservation.finish')} ${row.gpu_profile} ${formatDate(row.starts_at)}`} onclick={() => void updateStatus(row, 'finish')}>{t('gpuReservation.finish')}</Button>
								{/if}
							</div>
						</div>
						{#if row.running_after_end}<Alert tone="warning" class="mt-3">{t('gpuReservation.runningAfterEnd')}</Alert>{/if}
					</li>
				{/each}
			</ul>
			{#if reservations.length > BOOKING_PAGE_SIZE}
				<nav aria-label={t('gpuReservation.reservations')} class="mt-4 flex flex-wrap items-center justify-between gap-3">
					<Button variant="secondary" disabled={bookingPage <= 1} onclick={() => bookingPage -= 1}>{tc('pagination.previous')}</Button>
					<p class="text-sm tabular-nums text-ink-2" aria-live="polite">
						{tc('pagination.range', {
							start: (bookingPage - 1) * BOOKING_PAGE_SIZE + 1,
							end: Math.min(bookingPage * BOOKING_PAGE_SIZE, reservations.length),
							total: reservations.length,
						})}
					</p>
					<Button variant="secondary" disabled={bookingPage >= bookingPageCount} onclick={() => bookingPage += 1}>{tc('pagination.next')}</Button>
				</nav>
			{/if}
		{/if}
	</section>
</PageShell>
