<script lang="ts">
	import { gpuLabel } from '$lib/utils/residentGpu';
	import { onDestroy, onMount } from 'svelte';
	import { goto, pushState, replaceState } from '$app/navigation';
	import { page } from '$app/state';
	import { api } from '$lib/api/client';
	import type { BookingQuotaUsage } from '$lib/types/gpuReservation';
	import { BOOKING_QUOTA_PATH } from '$lib/utils/gpuBookingQuota';
	import { apiMut } from '$lib/api/mutations';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import GpuConnectionNotice from '$lib/components/gpu-reservation/GpuConnectionNotice.svelte';
	import GpuAccessPanel from '$lib/components/gpu-reservation/GpuAccessPanel.svelte';
	import GpuModeSettings from '$lib/components/gpu-reservation/GpuModeSettings.svelte';
	import GpuBookingQuotaSettings from '$lib/components/gpu-reservation/GpuBookingQuotaSettings.svelte';
	import GpuBookingAccessWindowSettings from '$lib/components/gpu-reservation/GpuBookingAccessWindowSettings.svelte';
	import NoticeToasts, { type Notice } from '$lib/components/ui/NoticeToasts.svelte';
	import GpuBookingQuotaSummary from '$lib/components/gpu-reservation/GpuBookingQuotaSummary.svelte';
	import SlidePanel from '$lib/components/SlidePanel.svelte';
	import GpuResidentDetail from '$lib/components/gpu-reservation/GpuResidentDetail.svelte';
	import GpuResidentManager from '$lib/components/gpu-reservation/GpuResidentManager.svelte';
	import GpuResidentReservationForm from '$lib/components/gpu-reservation/GpuResidentReservationForm.svelte';
	import GpuResidentTimeline from '$lib/components/gpu-reservation/GpuResidentTimeline.svelte';
	import GpuSshKeysDialog from '$lib/components/gpu-reservation/GpuSshKeysDialog.svelte';
	import { readGpuKeyChoice, rememberGpuKeyChoice } from '$lib/components/gpu-reservation/gpuKeyMemory';
	import GpuTutorialStart from '$lib/components/gpu-reservation/GpuTutorialStart.svelte';
	import ReservationVpn, { type VpnRelevance } from '$lib/components/gpu-reservation/ReservationVpn.svelte';
	import { GPU_SSH_KEYS_PATH } from '$lib/components/gpu-reservation/gpuSshKeys';
	import { Alert, Button, DateTimePicker, Field, Modal, PageHeader, PageShell, Pill, SelectInput, Tabs, TextInput } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t as to } from '$lib/i18n/ns/gpu-operations';
	import { t as td } from '$lib/i18n/ns/gpu-resident';
	import { t as tr } from '$lib/i18n/ns/gpu-reservation';
	import { t } from '$lib/i18n/ns/instance';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { auth, authReady, canWrite } from '$lib/stores/auth';
	import { gpuOperations } from '$lib/stores/gpuOperations.svelte';
	import type { ImageInfo } from '$lib/types/compute';
	import type { FlavorOption } from '$lib/types/flavor';
	import type {
		GpuReservation,
		GpuReservationSettings,
		GpuSshKey,
		GpuSshKeyRegistry,
		ReservationInstance,
		HistoryResponse,
	} from '$lib/types/gpuReservation';
	import type { Keypair } from '$lib/types/keypair';
	import type { NetworkInfo } from '$lib/types/networks';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { fromLocalDateTime, toLocalDateTime } from '$lib/utils/instanceUsage';
	import { consumerFlavorLabel } from '$lib/utils/flavorDisplay';
	import { t as tw } from '$lib/i18n/ns/vm-wizard';
	import { reservationErrorText, withLocalizedReservationErrors } from '$lib/utils/gpuReservationErrors';
	import {
		MAX_HORIZON_MS, MAX_RESERVATION_MS, RESERVATION_STEP_MS, canExtend, endsSoon, defaultResidentSelection, suggestedStart, reservationWindowInvalid, residentMutationLevel,
		type ReservationSelection,
	} from '$lib/utils/gpuReservationWindow';
	import { bookingGpuLabels, bookingHistoryWindows, timelineHistoryResolution } from '$lib/utils/gpuTimeline';
	import { ResidentHistory } from '$lib/utils/residentHistory.svelte';
	import { HIGH_PERFORMANCE_RULE_PATH, carriedChoice, isSystem, systemSize, withoutChoice, type HighPerformanceRule } from '$lib/utils/highPerformance';
	import { isValidGithubUsername } from '$lib/utils/instanceCreate';
	import { bookingResizeNotice, reservationStatusLabel as statusLabel } from '$lib/utils/residentStatus';

	import { readServerClock, sampleServerClock, type ServerClockResponse, type ServerClockSample } from '$lib/utils/gpuServerClock';

	let serverSample = $state<ServerClockSample | null>(null);
	let serverClock = $state<ReturnType<typeof readServerClock> | null>(null);
	/* The same local time as the schedule, driven by the server's clock. */
	const serverTimeFormat = $derived(new Intl.DateTimeFormat(intlLocale(), { hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }));
	const serverDateFormat = $derived(new Intl.DateTimeFormat(intlLocale(), { month: 'numeric', day: 'numeric', weekday: 'short', timeZoneName: 'short' }));

	$effect(() => {
		const { token, projectId } = $auth;
		serverSample = null;
		serverClock = null;
		if (!token || !projectId) return;
		const scope = { token, projectId };
		const controller = new AbortController();
		let sampling = false;
		function tick() {
			if (serverSample) serverClock = readServerClock(serverSample, performance.now(), Date.now());
		}
		async function sync() {
			if (sampling || document.visibilityState === 'hidden') return;
			sampling = true;
			const sent = performance.now();
			try {
				const body = await api.get<ServerClockResponse>('/api/v1/gpu-reservations/server-time', scope.token, scope.projectId, {
					cache: 'no-store', signal: controller.signal, timeoutMs: 5_000, suppressAuthRedirect: true,
				});
				const sample = sampleServerClock(body, sent, performance.now());
				if (sample && !controller.signal.aborted) {
					serverSample = sample;
					tick();
				}
			} catch {
				// Never substitute the browser clock if the server cannot be reached.
			} finally {
				sampling = false;
			}
		}
		const tickTimer = setInterval(tick, 1_000);
		const syncTimer = setInterval(sync, 60_000);
		document.addEventListener('visibilitychange', sync);
		void sync();
		return () => {
			controller.abort();
			clearInterval(tickTimer);
			clearInterval(syncTimer);
			document.removeEventListener('visibilitychange', sync);
		};
	});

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
		/** CPU and memory that all bookings share; null when the domain has no pool of its own. */
		compute?: Record<'vcpus' | 'ram_mb', Pick<CapacityProfile, 'domain_limit' | 'domain_in_use' | 'domain_available'>> | null;
	}

	// Only the form for instances created per booking uses this, and those are non-resident.
	const firstStart = suggestedStart(Date.now() + 30 * 60_000);
	const firstEnd = new Date(firstStart.getTime() + 60 * 60 * 1000);
	const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
	const HISTORY_DAYS = 120;
	const FUTURE_DAYS = 14;
	const BOOKING_WINDOW_DAYS = 30;
	const REFRESH_HISTORY_DAYS = 3;
	const BOOKING_PAGE_SIZE = 50;
	const METRICS_REFRESH_MS = 60_000;
	const DAY_MS = 86_400_000;
	const HISTORY_MS = HISTORY_DAYS * DAY_MS;

	let bookingQuota = $state<BookingQuotaUsage | null>(null);
	let settings = $state<GpuReservationSettings | null>(null);
	let capacity = $state<CapacitySnapshot | null>(null);
	let reservations = $state<GpuReservation[]>([]);
	let bookingPage = $state(1);
	let bookingHistoryAnchor = Date.now() - REFRESH_HISTORY_DAYS * DAY_MS;
	let allBookingHistory = false;
	let loadingBookingList = $state(false);
	let bookingHistoryTicket = 0;
	let refillBookingHistory: (() => void) | undefined;
	let bookingHistoryTimer: ReturnType<typeof setTimeout> | undefined;
	const loadedBookingDays = new Set<number>();
	const requestedBookingDays = new Map<number, AbortController>();
	let flavors = $state<FlavorOption[]>([]);
	let rule = $state<HighPerformanceRule | null>(null);
	/** What the wizard for ordinary instances carried over. */
	let carried = $state<{ size: string; gone: boolean } | null>(null);
	let images = $state<ImageInfo[]>([]);
	let keypairs = $state<Keypair[]>([]);
	let keyRegistry = $state<GpuSshKeyRegistry | null>(null);
	let keysLoading = $state(false);
	let keysLoadFailed = $state(false);
	let keysDialogOpen = $state(false);
	let keysGeneration = 0;
	let networks = $state<NetworkInfo[]>([]);
	let loading = $state(true);
	let error = $state('');
	let actionError = $state('');
	let saving = $state(false);
	let generation = 0;
	let scopeKey = '';
	let unsubscribeAuth: (() => void) | undefined;
	let dataScope = '';
	let metricsTimer: ReturnType<typeof setInterval> | undefined;

	const GRAPH_KEY = 'gpu-reservations-graph';
	const measurements = new ResidentHistory(async (params, signal) => {
		const { token, projectId } = $auth;
		if (!token || !projectId) throw new Error('signed out');
		return api.get<HistoryResponse>(`/api/v1/gpu-reservations/resident-metrics/history?${params}`, token, projectId, { refresh: true, signal });
	}, () => Date.now() - HISTORY_MS);
	let graph = $state(typeof localStorage === 'undefined' ? 'use' : localStorage.getItem(GRAPH_KEY) ?? 'use');
	let now = $state(Date.now());
	let selectedId = $state<string | null>(null);
	let bookingDraft = $state<(ReservationSelection & { residentId?: string }) | undefined>(undefined);

	/** The open booking was opened to extend it. */
	let extending = $state(false);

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

	const mode = $derived(settings?.mode ?? 'on_demand');
	const residents = $derived(settings?.resident_instances ?? []);
	let vpnAvailable = $state(false);
	let vpnOnlyAvailable = $state(false);
	let vpnRelevance = $state<VpnRelevance | null>(null);
	type PageTab = 'reservations' | 'vpn' | 'manage' | 'quota';
	const canManage = $derived(Boolean(settings?.can_manage));
	const resident = $derived(mode === 'resident');
	const tabItems = $derived([
		{ value: 'reservations', label: to('tab.reservations'), panelId: 'gpu-panel-reservations' },
		...(resident && vpnRelevance?.shown ? [{ value: 'vpn', label: to('tab.vpn'), panelId: 'gpu-panel-vpn', dataTour: 'gpu-tab-vpn' }] : []),
		...(canManage ? [{ value: 'manage', label: to('tab.manage'), panelId: 'gpu-panel-manage', dataTour: 'gpu-tab-manage' },
			{ value: 'quota', label: tr('quota.title'), panelId: 'gpu-panel-quota' }] : []),
	]);
	const requestedTab = $derived(page.url.searchParams.get('tab'));
	/** A tab this person cannot see is never shown, not even for a moment: until the role is known only the default exists. */
	const tab = $derived((tabItems.find((item) => item.value === requestedTab)?.value ?? 'reservations') as PageTab);
	const vpnRequired = $derived(vpnRelevance?.required ?? []);
	const vpnResidents = $derived(vpnRequired.map((row) => row.id));
	const vpnBookings = $derived(reservations.filter((row) => row.mode === 'resident' && row.can_manage)
		.map((row) => [row.reservation_id, row.status, row.starts_at, row.ends_at].join()).join(';'));
	const residentReservations = $derived(reservations.filter((row) => row.mode === 'resident'));
	const selected = $derived(reservations.find((row) => row.reservation_id === selectedId) ?? null);
	/** Own bookings whose end is near; it is time to decide whether to extend them. */
	const endingSoon = $derived($canWrite ? reservations.filter((row) => endsSoon(row, now)) : []);
	// Notices are toasts, so that the schedule starts right under the toolbar.
	const notices = $derived.by((): Notice[] => {
		const list: Notice[] = [];
		if (settings && carried) list.push({
			kind: 'gpu-carried', keys: [`carried:${carried.size}:${carried.gone}`], tone: carried.gone ? 'warning' : 'info',
			lines: [carried.gone ? tr('hpc.chosenGone') : tr(resident ? 'hpc.chosenResident' : 'hpc.chosen', { size: carried.size })],
			actions: resident && canManage && tab !== 'manage' ? [{ label: tr('hpc.manage'), onclick: () => openTab('manage') }] : [],
		});
		if (!settings || tab !== 'reservations') return list;
		// One key per booking and end time: closing one warning never silences another.
		for (const row of endingSoon) list.push({
			kind: `gpu-ending:${row.reservation_id}`, keys: [`ending:${row.reservation_id}:${row.ends_at}`], tone: 'warning', urgent: true,
			lines: [tr('extend.soon', { name: residentName(row.resident_id) ?? row.instance_request?.name ?? row.gpu_profile, time: formatDate(row.ends_at) })],
			actions: [{ label: tr('extend.action'), onclick: () => selectReservation(row.reservation_id, true) }],
		});
		if (resident && vpnRequired.length) list.push({
			kind: 'gpu-vpn', keys: vpnRequired.map((row) => `vpn:${row.id}`), tone: 'info', tour: 'gpu-vpn-pointer',
			lines: [to('vpn.needed', { names: vpnRequired.map((row) => row.name).join(', ') })],
			actions: [{ label: to('vpn.open'), onclick: openVpn }],
		});
		if (resident) list.push({
			kind: 'gpu-preparation', keys: ['preparation'], tone: 'warning',
			lines: [`${tr('notice.ready')} ${tr('notice.prepare')}`, `${tr('notice.resources')} ${tr('notice.lightWork')}`],
		});
		else list.push({ kind: 'gpu-intro', keys: ['intro'], tone: 'info', lines: [t('gpuReservation.intro')] });
		if (rule) list.push({
			kind: 'gpu-hpc-rule', keys: ['hpc-rule'], tone: 'info',
			lines: [tr('hpc.rule', { vcpus: rule.min_vcpus, ram: rule.over_ram_gib, hours: rule.max_hours })],
		});
		return list;
	});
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
	const systemFlavors = $derived(flavors.filter(isSystem));
	const bookable = $derived([...gpuFlavors, ...systemFlavors]);
	const bookingPageCount = $derived(Math.max(1, Math.ceil(reservations.length / BOOKING_PAGE_SIZE)));
	const visibleReservations = $derived(reservations.slice(
		(bookingPage - 1) * BOOKING_PAGE_SIZE,
		bookingPage * BOOKING_PAGE_SIZE,
	));
	const startMax = $derived(toLocalDateTime(new Date(Date.now() + MAX_HORIZON_MS).toISOString()));
	const endMax = $derived.by(() => {
		const start = fromLocalDateTime(startsLocal);
		return start ? toLocalDateTime(new Date(Date.parse(start) + MAX_RESERVATION_MS).toISOString()) : undefined;
	});
	const windowInvalid = $derived(reservationWindowInvalid(startsLocal, endsLocal, Date.now(), editing));
	const leadMinutes = $derived(settings?.on_demand_lead_minutes ?? 30);
	const legacyMin = $derived(Math.ceil((now + leadMinutes * 60_000) / 60_000) * 60_000);
	const legacyTooSoon = $derived(Date.parse(fromLocalDateTime(startsLocal) ?? '') < now + leadMinutes * 60_000
		&& (!editing || fromLocalDateTime(startsLocal) !== editing.starts_at));
	const missingAccess = $derived(accessMode === 'key' ? !keyName : !githubUsername.trim());
	const canSubmit = $derived(Boolean($canWrite && !loading && !saving && bookable.length > 0 && images.length > 0));

	$effect(() => {
		if (accessMode !== 'github') githubError = '';
	});

	function residentName(residentId: string | null): string | null {
		return residents.find((resident) => resident.resident_id === residentId)?.name ?? null;
	}

	function formatDate(value: string): string {
		return new Intl.DateTimeFormat(intlLocale(), {
			year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
		}).format(new Date(value));
	}

	function bookingName(flavor: FlavorOption | undefined): string {
		if (!flavor) return '';
		return flavor.gpu_primary_aliases?.[0]?.profile_name ?? systemSize(flavor.vcpus, flavor.ram);
	}

	/** Memory is counted in MiB and shown in GiB. */
	function inGib(value: number | null): number | null {
		return value === null || value < 0 ? value : Math.floor(value / 1024);
	}

	function capacityValue(value: number | null): string {
		return value === -1 ? '∞' : value === null ? '—' : String(value);
	}

	async function readBookingWindow(token: string, projectId: string, from: number, to: number, signal?: AbortSignal): Promise<GpuReservation[]> {
		const result: GpuReservation[] = [];
		const params = new URLSearchParams({ from: new Date(from).toISOString(), to: new Date(to).toISOString() });
		let cursor: string | null = null;
		do {
			if (cursor) params.set('cursor', cursor);
			const page = await api.get<{ items: GpuReservation[]; next_cursor: string | null }>(
				`/api/v1/gpu-reservations?${params}`, token, projectId, { refresh: true, signal },
			);
			result.push(...page.items);
			cursor = page.next_cursor;
		} while (cursor && !signal?.aborted);
		return result;
	}

	function sortBookings(rows: Iterable<GpuReservation>): GpuReservation[] {
		return [...rows].sort((left, right) => Date.parse(left.starts_at) - Date.parse(right.starts_at)
			|| left.reservation_id.localeCompare(right.reservation_id));
	}

	async function loadAllReservations(token: string, projectId: string, request: number, start: number): Promise<GpuReservation[]> {
		const end = Date.now() + FUTURE_DAYS * DAY_MS;
		const rows = new Map<string, GpuReservation>();
		for (let from = start; from < end; from += BOOKING_WINDOW_DAYS * DAY_MS) {
			const chunk = await readBookingWindow(token, projectId, from, Math.min(from + BOOKING_WINDOW_DAYS * DAY_MS, end));
			if (request !== generation) return [];
			for (const row of chunk) rows.set(row.reservation_id, row);
		}
		return sortBookings(rows.values());
	}

	function stopBookingHistory(): void {
		bookingHistoryTicket++;
		refillBookingHistory = undefined;
		clearTimeout(bookingHistoryTimer);
		for (const controller of requestedBookingDays.values()) controller.abort();
		requestedBookingDays.clear();
	}

	/** Recent and future bookings are already available. Backfill only historic days near the viewport. */
	function scheduleBookingHistory(from: number, to: number): void {
		if (allBookingHistory || loadingBookingList || !from || !to) return;
		clearTimeout(bookingHistoryTimer);
		const ticket = ++bookingHistoryTicket;
		refillBookingHistory = undefined;
		const wanted = bookingHistoryWindows(from, to, bookingHistoryAnchor, bookingHistoryAnchor + REFRESH_HISTORY_DAYS * DAY_MS - HISTORY_MS);
		for (const [start, controller] of requestedBookingDays) {
			if (wanted.some(([day]) => day === start)) continue;
			controller.abort();
			requestedBookingDays.delete(start);
		}
		const attempted = new Set<number>();
		const fill = (): void => {
			if (ticket !== bookingHistoryTicket) return;
			const { token, projectId } = $auth;
			if (!token || !projectId) return;
			for (const [start, end] of wanted) {
				if (requestedBookingDays.size >= 3) break;
				if (loadedBookingDays.has(start) || requestedBookingDays.has(start) || attempted.has(start)) continue;
				attempted.add(start);
				const controller = new AbortController();
				requestedBookingDays.set(start, controller);
				void readBookingWindow(token, projectId, start, end, controller.signal).then((rows) => {
					if (controller.signal.aborted) return;
					loadedBookingDays.add(start);
					const merged = new Map(rows.map((row) => [row.reservation_id, row]));
					for (const row of reservations) merged.set(row.reservation_id, row);
					reservations = sortBookings(merged.values());
				}, (caught) => {
					if (!controller.signal.aborted) error = reservationErrorText(caught, t('gpuReservation.loadError'));
				}).finally(() => {
					if (requestedBookingDays.get(start) === controller) requestedBookingDays.delete(start);
					refillBookingHistory?.();
				});
			}
		};
		bookingHistoryTimer = setTimeout(() => { refillBookingHistory = fill; fill(); }, 150);
	}

	async function showBookingList(): Promise<void> {
		if (allBookingHistory || loadingBookingList) return;
		loadingBookingList = true;
		stopBookingHistory();
		try { await refreshBookings(true); } finally { loadingBookingList = false; }
	}

	/** Only what is in view is read, and the view itself never moves here. */
	function loadMetrics(): void {
		now = Date.now();
		if ($auth.token && $auth.projectId && settings?.mode === 'resident') measurements.refresh();
	}

	async function loadPersonalKeys(): Promise<void> {
		const { token, projectId, userId } = $auth;
		if (!token || !projectId) return;
		const request = ++keysGeneration;
		keysLoading = true;
		keysLoadFailed = false;
		try {
			const registry = await api.get<GpuSshKeyRegistry>(GPU_SSH_KEYS_PATH, token, projectId, { refresh: true });
			if (request === keysGeneration && $auth.userId === userId && $auth.projectId === projectId) keyRegistry = registry;
		} catch {
			if (request === keysGeneration) keysLoadFailed = true;
		} finally {
			if (request === keysGeneration) keysLoading = false;
		}
	}

	function openPersonalKeys(): void {
		if (!$auth.token || !$auth.projectId) return;
		keysDialogOpen = true;
		if (!keysLoading) void loadPersonalKeys();
	}

	function recordRegisteredKey(key: GpuSshKey): void {
		if (!keyRegistry) {
			void loadPersonalKeys();
			return;
		}
		keysGeneration += 1;
		keysLoading = false;
		keysLoadFailed = false;
		if (!keyRegistry.keys.some((entry) => entry.key_id === key.key_id)) {
			keyRegistry = { ...keyRegistry, keys: [...keyRegistry.keys, key] };
		}
	}

	function removeRegisteredKey(keyId: string): void {
		keysGeneration += 1;
		keysLoading = false;
		keysLoadFailed = false;
		if (keyRegistry) keyRegistry = { ...keyRegistry, keys: keyRegistry.keys.filter((key) => key.key_id !== keyId) };
	}

	function resetScope(): void {
		bookingQuota = null;
		settings = null;
		capacity = null;
		reservations = [];
		bookingPage = 1;
		allBookingHistory = false;
		loadingBookingList = false;
		loadedBookingDays.clear();
		stopBookingHistory();
		flavors = [];
		images = [];
		keypairs = [];
		keyRegistry = null;
		keysLoading = false;
		keysLoadFailed = false;
		keysDialogOpen = false;
		keysGeneration += 1;
		networks = [];
		measurements.reset();
		selectedId = null;
		editing = null;
		bookingDraft = undefined;
	}

	async function loadBookingQuota(): Promise<void> {
		const { token, projectId } = $auth;
		if (!token || !projectId) return;
		const request = ++quotaGeneration;
		const quota = await api.get<BookingQuotaUsage>(BOOKING_QUOTA_PATH, token, projectId, { refresh: true })
			.catch(() => null);
		if (request === quotaGeneration && token === $auth.token && projectId === $auth.projectId) bookingQuota = quota && Number.isSafeInteger(quota.used) ? quota : null;
	}

	let quotaGeneration = 0;

	async function loadData(): Promise<void> {
		const token = $auth.token;
		const projectId = $auth.projectId;
		const userId = $auth.userId;
		const request = ++generation;
		stopBookingHistory();
		if (!token || !projectId) {
			dataScope = '';
			resetScope();
			error = '';
			actionError = '';
			loading = false;
			return;
		}
		const nextDataScope = `${userId ?? ''}:${projectId}`;
		if (nextDataScope !== dataScope) {
			dataScope = nextDataScope;
			resetScope();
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
			const clock = Date.now();
			const anchor = clock - REFRESH_HISTORY_DAYS * DAY_MS;
			const directBooking = page.url.searchParams.has('booking');
			const settingsRequest = api.get<GpuReservationSettings>('/api/v1/gpu-reservations/settings', token, projectId, { refresh: true });
			void loadBookingQuota();
			const [nextSettings, nextCapacity, nextReservations, nextFlavors, nextImages, nextKeypairs, nextNetworks] = await Promise.all([
				settingsRequest,
				api.get<CapacitySnapshot>('/api/v1/gpu-reservations/capacity', token, projectId),
				settingsRequest.then((next) => loadAllReservations(token, projectId, request, next.mode === 'resident' && !directBooking ? anchor : clock - HISTORY_MS)),
				api.get<FlavorOption[]>('/api/v1/flavors', token, projectId, { refresh: true }),
				api.get<ImageInfo[]>('/api/v1/images', token, projectId, { refresh: true }),
				api.get<Keypair[]>('/api/v1/keypairs', token, projectId, { refresh: true }),
				api.get<NetworkInfo[]>('/api/v1/networks', token, projectId, { refresh: true }),
			]);
			if (request !== generation || token !== $auth.token || projectId !== $auth.projectId) return;
			settings = nextSettings;
			capacity = nextCapacity;
			bookingHistoryAnchor = anchor;
			allBookingHistory = nextSettings.mode !== 'resident' || directBooking;
			loadedBookingDays.clear();
			reservations = nextReservations;
			bookingPage = 1;
			if (!allBookingHistory) scheduleBookingHistory(shown.from, shown.to);
			flavors = nextFlavors;
			images = nextImages.filter((image) => image.status.toLowerCase() === 'active');
			keypairs = nextKeypairs;
			networks = nextNetworks.filter((network) => !network.is_external);
			if (!flavorId && bookable.length) flavorId = bookable[0].id;
			if (!imageId && images.length) imageId = images[0].id;
			if (!keyName && keypairs.length) keyName = keypairs[0].name;
			takeChoice();
			loadMetrics();
			// Only for the introduction; the page works without it.
			void api.get<HighPerformanceRule>(HIGH_PERFORMANCE_RULE_PATH, token, projectId)
				.then((value) => { if (request === generation) rule = value; }, () => undefined);
		} catch (caught) {
			if (request === generation && token === $auth.token && projectId === $auth.projectId) {
				error = reservationErrorText(caught, t('gpuReservation.loadError'));
			}
		} finally {
			if (request === generation) loading = false;
		}
	}

	/** Fills the form with what the wizard for ordinary instances carried over, once. */
	function takeChoice(): void {
		const choice = carriedChoice(page.url.searchParams);
		if (!choice || carried) return;
		const flavor = bookable.find((entry) => entry.id === choice.flavor);
		carried = { size: flavor ? systemSize(flavor.vcpus, flavor.ram) : '', gone: !flavor };
		if (flavor && settings?.mode !== 'resident') {
			flavorId = flavor.id;
			if (images.some((image) => image.id === choice.image)) imageId = choice.image;
			if (networks.some((network) => network.id === choice.network)) networkId = choice.network;
			instanceName = choice.name.slice(0, 64);
		}
		setTimeout(() => void goto(withoutChoice(window.location.href), { replaceState: true, reset: false }));
	}

	/** Re-reads booking and instance state in place; an open form keeps its input. */
	async function refreshBookings(force = false): Promise<void> {
		const token = $auth.token;
		const projectId = $auth.projectId;
		const request = generation;
		if (!token || !projectId || !settings || loading) return;
		const since = force ? Date.now() - HISTORY_MS : Math.max(bookingHistoryAnchor, Date.now() - REFRESH_HISTORY_DAYS * DAY_MS);
		try {
			const bookings = Promise.all([
				api.get<GpuReservationSettings>('/api/v1/gpu-reservations/settings', token, projectId, { refresh: true }),
				api.get<CapacitySnapshot>('/api/v1/gpu-reservations/capacity', token, projectId, { refresh: true }),
				loadAllReservations(token, projectId, request, since),
			]);
			void loadBookingQuota();
			const [nextSettings, nextCapacity, recent] = await bookings;
			if (request !== generation || token !== $auth.token || projectId !== $auth.projectId) return;
			settings = nextSettings;
			capacity = nextCapacity;
			const fresh = new Set(recent.map((row) => row.reservation_id));
			reservations = sortBookings([...reservations.filter((row) => Date.parse(row.ends_at) <= since && !fresh.has(row.reservation_id)), ...recent]);
			if (force) {
				allBookingHistory = true;
				stopBookingHistory();
			}
			now = Date.now();
			error = '';
			if (force) loadMetrics();
		} catch (caught) {
			if (request === generation && token === $auth.token && projectId === $auth.projectId) {
				error = reservationErrorText(caught, t('gpuReservation.loadError'));
			}
		}
	}

	let refreshing = $state(false);
	const ar = createAutoRefresh((force) => refreshBookings(force), { storageKey: 'gpu-reservations', invokeOnMount: false });
	async function refreshNow(): Promise<void> {
		refreshing = true;
		try {
			await ar.refresh();
		} finally {
			refreshing = false;
		}
	}

	async function finishResident(row: GpuReservation): Promise<void> {
		if (await confirmDialog(tr('reserve.confirmFinish'))) await updateStatus(row, 'finish');
	}

	function resetForm(): void {
		editing = null;
		carried = null;
		flavorId = bookable[0]?.id ?? '';
		imageId = images[0]?.id ?? '';
		networkId = '';
		instanceName = '';
		const remembered = readGpuKeyChoice($auth.userId);
		const keypair = keypairs.find((row) => `kp:${row.name}` === remembered?.key);
		accessMode = keypairs.length && remembered?.source !== 'github' ? 'key' : 'github';
		keyName = keypair?.name ?? keypairs[0]?.name ?? '';
		githubUsername = remembered?.githubUsername ?? '';
		const start = suggestedStart(Date.now() + leadMinutes * 60_000);
		startsLocal = toLocalDateTime(start.toISOString());
		endsLocal = toLocalDateTime(new Date(start.getTime() + 60 * 60 * 1000).toISOString());
	}

	function editReservation(row: GpuReservation): void {
		if (!$canWrite || !row.can_manage || !row.instance_request || !row.revision) return;
		const request = row.instance_request;
		editing = row;
		flavorId = request.flavor_id ?? '';
		imageId = request.image_id ?? '';
		networkId = request.network_id ?? '';
		instanceName = request.name ?? '';
		accessMode = request.key_name ? 'key' : 'github';
		keyName = request.key_name ?? '';
		githubUsername = request.github_username ?? '';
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
		if (legacyTooSoon) { error = td('power.lead', { minutes: leadMinutes }); return; }
		const endsAt = fromLocalDateTime(endsLocal);
		const token = $auth.token;
		const projectId = $auth.projectId;
		if (!startsAt || !endsAt || !token || !projectId) return;
		saving = true;
		try {
			if (editing) {
				await apiMut(t('gpuReservation.save'), () => withLocalizedReservationErrors(() => api.put(
					`/api/v1/gpu-reservations/${editing!.reservation_id}`,
					{ revision: editing!.revision, starts_at: startsAt, ends_at: endsAt, instance: buildInstanceRequest() },
					token,
					projectId,
				)));
			} else {
				const reservationId = crypto.randomUUID();
				await apiMut(t('gpuReservation.reserve'), () => withLocalizedReservationErrors(() => api.post(
					'/api/v1/gpu-reservations',
					{ reservation_id: reservationId, starts_at: startsAt, ends_at: endsAt, instance: buildInstanceRequest() },
					token,
					projectId,
					{ idempotencyKey: reservationId },
				)));
				gpuOperations.track({ id: reservationId, kind: 'booking', startsAt, name: instanceName.trim() || bookingName(flavors.find((flavor) => flavor.id === flavorId)) });
			}
			rememberGpuKeyChoice($auth.userId, accessMode === 'github'
				? { source: 'github', githubUsername: githubUsername.trim() }
				: { source: 'mine', key: `kp:${keyName}` });
			resetForm();
			await loadData();
		} catch (caught) {
			actionError = reservationErrorText(caught, t('gpuReservation.actionFailed'));
		} finally {
			saving = false;
		}
	}

	async function updateStatus(row: GpuReservation, action: 'cancel' | 'finish'): Promise<void> {
		const token = $auth.token;
		const projectId = $auth.projectId;
		if (!$canWrite || !token || !projectId || !row.can_manage) return;
		actionError = '';
		try {
			await apiMut(action === 'cancel' ? tc('actions.cancel') : t('gpuReservation.finish'), () => withLocalizedReservationErrors(() => api.post(
				`/api/v1/gpu-reservations/${row.reservation_id}/${action}`,
				{},
				token,
				projectId,
			)));
			await loadData();
		} catch (caught) {
			actionError = reservationErrorText(caught, t('gpuReservation.actionFailed'));
		}
	}

	function selectReservation(reservationId: string, extend = false): void {
		extending = extend;
		bookingDraft = undefined;
		now = Date.now();
		selectedId = reservationId;
	}

	function openRegistration(residentId?: string, selection?: ReservationSelection): void {
		if (!$canWrite || loading) return;
		selectedId = null;
		now = Date.now();
		bookingDraft = { ...(selection ?? defaultResidentSelection(now)), residentId };
	}

	function closeBooking(): void {
		selectedId = null;
		bookingDraft = undefined;
	}

	let shown = { from: 0, to: 0 };
	function showPeriod(from: number, to: number): void {
		shown = { from, to };
		if (settings?.mode === 'resident') {
			measurements.show(timelineHistoryResolution(to - from), graph, from, to);
			scheduleBookingHistory(from, to);
		}
	}

	function changeGraph(next: string): void {
		graph = next;
		localStorage.setItem(GRAPH_KEY, next);
		showPeriod(shown.from, shown.to);
	}

	function tabUrl(next: PageTab): URL {
		// Kit keeps page.url at the loaded route during shallow navigation, so read the address itself.
		const url = new URL(window.location.href);
		if (next === 'reservations') url.searchParams.delete('tab');
		else url.searchParams.set('tab', next);
		return url;
	}

	function openTab(next: string): void {
		if (next === tab) return;
		const url = tabUrl(next as PageTab);
		url.searchParams.delete('resident');
		void goto(url, { reset: false });
	}

	function openVpn(): void {
		closeBooking();
		openTab('vpn');
	}

	// A link to a tab that this person may not see, or that does not exist, leads to the default tab.
	$effect(() => {
		if (!settings || !requestedTab || requestedTab === tab) return;
		if (requestedTab === 'vpn' && resident && vpnRelevance === null) return; // Not known yet.
		const timer = setTimeout(() => void goto(tabUrl('reservations'), { replaceState: true, reset: false, state: page.state }));
		return () => clearTimeout(timer);
	});

	// The progress card links to one booking.
	let openedBooking = '';
	$effect(() => {
		const id = page.url.searchParams.get('booking');
		if (!id || id === openedBooking || !reservations.some((row) => row.reservation_id === id)) return;
		openedBooking = id;
		selectReservation(id);
		const timer = setTimeout(() => {
			const url = new URL(window.location.href);
			url.searchParams.delete('booking');
			openedBooking = '';
			void goto(url, { replaceState: true, reset: false });
		});
		return () => clearTimeout(timer);
	});

	function openInstance(instanceId: string): void {
		void goto(`/dashboard/compute/instances?instance=${encodeURIComponent(instanceId)}`);
	}

	// The dashboard remounts this page on a project or session change while the history entry survives,
	// so each entry records its owner. A direct link or reload has no state yet and is stamped below.
	const detailOwner = $derived(sessionScopeKey($auth));
	const residentDetail = $derived.by(() => {
		if (page.state.gpuResidentDetail !== undefined) return page.state.gpuResidentDetail;
		const id = page.url.searchParams.get('resident');
		return id ? { id, owner: null, pushed: false } : null;
	});
	const residentDetailId = $derived($authReady && residentDetail && (residentDetail.owner ?? detailOwner) === detailOwner
		? residentDetail.id : null);
	let closingDetail = false;

	function residentUrl(id?: string): URL {
		// Kit keeps page.url at the loaded route during shallow navigation.
		const url = new URL(window.location.href);
		if (id) url.searchParams.set('resident', id);
		else url.searchParams.delete('resident');
		return url;
	}

	function openResidentDetail(id: string): void {
		if (id === residentDetailId) return;
		const state = { ...page.state, gpuResidentDetail: {
			id, owner: detailOwner, pushed: residentDetailId ? !!residentDetail?.pushed : true,
		} };
		if (residentDetailId) replaceState(residentUrl(id), state);
		else pushState(residentUrl(id), state);
	}

	function clearResidentDetail(): void {
		replaceState(residentUrl(), { ...page.state, gpuResidentDetail: null });
	}

	function closeResidentDetail(): void {
		if (!residentDetail?.pushed) return clearResidentDetail();
		// history.back() is asynchronous; a second Escape must not leave the schedule.
		if (closingDetail) return;
		closingDetail = true;
		history.back();
	}

	$effect(() => {
		void residentDetailId;
		closingDetail = false;
	});

	$effect(() => {
		const detail = residentDetail;
		const owner = detailOwner;
		if (!$authReady || !detail || detail.owner === owner) return;
		// Deferred because Kit rejects replaceState until its router has started.
		const timer = setTimeout(() => {
			if (detail.owner === null) replaceState(residentUrl(detail.id), { ...page.state, gpuResidentDetail: { ...detail, owner } });
			else clearResidentDetail();
		});
		return () => clearTimeout(timer);
	});

	onMount(() => {
		unsubscribeAuth = auth.subscribe((value) => {
			const nextScope = `${value.userId ?? ''}:${value.projectId ?? ''}:${value.token ?? ''}`;
			if (nextScope === scopeKey) return;
			scopeKey = nextScope;
			void loadData();
			void loadPersonalKeys();
		});
		metricsTimer = setInterval(() => {
			if (document.visibilityState === 'visible') loadMetrics();
		}, METRICS_REFRESH_MS);
	});
	onDestroy(() => {
		generation += 1;
		measurements.stop();
		stopBookingHistory();
		keysGeneration += 1;
		unsubscribeAuth?.();
		clearInterval(metricsTimer);
	});
</script>

<svelte:head>
	<title>{t('gpuReservation.title')} · Afterglow</title>
</svelte:head>

{#snippet clockDisplay()}
	<div class="server-clock" data-testid="server-clock">
		<span class="server-clock-label">{tr('serverClock.label')}{#if serverClock} · {serverDateFormat.format(serverClock.serverMs)}{/if}</span>
		{#if serverClock}
			<time class="server-clock-time" datetime={new Date(serverClock.serverMs).toISOString()}>{serverTimeFormat.format(serverClock.serverMs)}</time>
		{:else}
			<span class="server-clock-time" aria-hidden="true">--:--:--</span>
		{/if}
	</div>
{/snippet}

<PageShell class="space-y-5 pb-24" wide={resident && tab === 'reservations'}>
	{#if settings}
		<PageHeader breadcrumb={t('gpuReservation.breadcrumb')} title={t('gpuReservation.title')} overflow={!resident && $auth.token && $auth.projectId ? headerMenu : undefined}>
			{#snippet actions()}
				<GpuConnectionNotice />
				{@render clockDisplay()}
			{/snippet}
		</PageHeader>
		{#if tabItems.length > 1}
			<Tabs id="gpu-tabs" value={tab} items={tabItems} onchange={openTab} ariaLabel={to('tab.label')} />
		{/if}
	{/if}

	<div aria-live="polite" aria-atomic="true" class:sr-only={!serverClock?.skewed}>
		{#if serverClock?.skewed}<p class="text-xs text-state-warning-text">{tr('serverClock.skew')}</p>{/if}
	</div>

	{#if error}
		<Alert tone="danger">{error}</Alert>
		<Button variant="secondary" onclick={() => void loadData()}>{tc('autoRefresh.refreshNow')}</Button>
	{/if}
	{#if actionError}<Alert tone="danger">{actionError}</Alert>{/if}


	<NoticeToasts {notices} />

	{#if !settings}
		{#if loading}
			<section aria-busy="true" class="min-w-0 rounded-lg border border-line bg-surface-base p-4 md:p-6">
				<LoadingState variant="surface" label={tc('state.loading')} />
			</section>
		{/if}
	{:else}
	{#if resident}
		<!-- Mounted in every tab: it is what knows whether a VPN tab is needed at all. -->
		<div id="gpu-panel-vpn" role="tabpanel" aria-labelledby="gpu-tabs-vpn" tabindex="0" hidden={tab !== 'vpn'} data-tour="gpu-vpn-panel">
			<ReservationVpn refreshKey={vpnBookings} bind:available={vpnAvailable} bind:privateOnlyAvailable={vpnOnlyAvailable} bind:relevance={vpnRelevance} />
		</div>
	{/if}
	{#if canManage && tab === 'manage'}
		<div id="gpu-panel-manage" role="tabpanel" aria-labelledby="gpu-tabs-manage" tabindex="0" class="space-y-5">
			{#if resident}
				<GpuResidentManager {residents} {vpnAvailable} {vpnOnlyAvailable} {canManage} managementAccount={settings.management_account} managementPublicKey={settings.management_public_key} externalEnabled={settings.external_servers_enabled ?? false} externalSetupCommand={settings.external_setup_command} setupAvailable={settings.server_setup_available ?? false} onchanged={() => refreshBookings()} onopendetail={$authReady ? openResidentDetail : undefined} />
			{/if}
			{#if settings.mode === 'on_demand'}<GpuModeSettings mode={settings.mode} onchanged={loadData} />{/if}
		</div>
	{/if}
	{#if canManage && tab === 'quota'}
		<div id="gpu-panel-quota" role="tabpanel" aria-labelledby="gpu-tabs-quota" tabindex="0" class="space-y-4">
			<GpuBookingQuotaSettings onchanged={loadBookingQuota} />
			<GpuBookingAccessWindowSettings />
		</div>
	{/if}
	{#if tab === 'reservations'}
	<div id="gpu-panel-reservations" class:resident-schedule={resident} class="space-y-5" {...(tabItems.length > 1 ? { role: 'tabpanel', 'aria-labelledby': 'gpu-tabs-reservations', tabindex: 0 } : {})}>
	{#if resident}
		{#key $auth.userId}
		<GpuResidentTimeline
			lanes={residents}
			{flavors}
			list={reservationList}
			onlist={showBookingList}
			refresh={refreshButton}
			refreshInterval={refreshIntervalControl}
			quota={bookingQuota}
			tutorial={tutorialStart}
			onopendetail={$authReady ? openResidentDetail : undefined}
			onopenkeys={$auth.token && $auth.projectId ? openPersonalKeys : undefined}
			tiles={measurements.tiles}
			readings={measurements.readings}
			readAt={measurements.readAt}
			metricsError={measurements.failed}
			reservations={residentReservations}
			zoomUser={$auth.userId}
			{now}
			{graph}
			historyMs={HISTORY_MS}
			canRegister={$canWrite && !loading}
			{selectedId}
			{statusLabel}
			ongraph={changeGraph}
			onview={showPeriod}
			onregister={openRegistration}
			onselect={selectReservation}
		>
			{#snippet mobileHelpExtra()}
				{#if rule}<p>{tr('hpc.rule', { vcpus: rule.min_vcpus, ram: rule.over_ram_gib, hours: rule.max_hours })}</p>{/if}
			{/snippet}
		</GpuResidentTimeline>
		{/key}
	{:else}
		<section aria-labelledby="gpu-capacity-title" aria-busy={loading} class="min-w-0 rounded-lg border border-line bg-surface-base p-4 md:p-6">
			<h2 id="gpu-capacity-title" class="mb-3 text-lg font-semibold text-ink-0">{t('gpuReservation.capacity')}</h2>
			{#if loading}
				<LoadingState variant="surface" label={tc('state.loading')} />
			{:else if capacity?.profiles.length || capacity?.compute}
				<ul class="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
					{#each capacity.profiles as profile (profile.resource_class)}
						<li class="min-w-0 rounded-md border border-line p-3">
							<p class="font-medium text-ink-0">{profile.name}</p>
							<p class="mt-1 text-sm text-ink-2">{t('gpuReservation.domainUsage', { used: capacityValue(profile.domain_in_use), limit: capacityValue(profile.domain_limit), available: capacityValue(profile.domain_available) })}</p>
							<p class="text-xs text-ink-2">{t('gpuReservation.projectUsage', { used: capacityValue(profile.project_in_use), limit: capacityValue(profile.project_limit), available: capacityValue(profile.project_available) })}</p>
						</li>
					{/each}
					{#if capacity.compute}
						{@const { vcpus, ram_mb } = capacity.compute}
						<li class="min-w-0 rounded-md border border-line p-3">
							<p class="font-medium text-ink-0">vCPU</p>
							<p class="mt-1 text-sm text-ink-2">{t('gpuReservation.domainUsage', { used: capacityValue(vcpus.domain_in_use), limit: capacityValue(vcpus.domain_limit), available: capacityValue(vcpus.domain_available) })}</p>
						</li>
						<li class="min-w-0 rounded-md border border-line p-3">
							<p class="font-medium text-ink-0">{tr('hpc.memory')}</p>
							<p class="mt-1 text-sm text-ink-2">{t('gpuReservation.domainUsage', { used: capacityValue(inGib(ram_mb.domain_in_use)), limit: capacityValue(inGib(ram_mb.domain_limit)), available: capacityValue(inGib(ram_mb.domain_available)) })}</p>
						</li>
					{/if}
				</ul>
			{:else if !systemFlavors.length}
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
					{#if !editing}<GpuBookingQuotaSummary quota={bookingQuota} detail />{/if}
					{#if legacyTooSoon}<p class="text-sm text-state-danger-text" role="alert">{td('power.lead', { minutes: leadMinutes })}</p>{/if}
					<input type="hidden" name="starts_at" value={fromLocalDateTime(startsLocal) ?? ''} />
					<input type="hidden" name="ends_at" value={fromLocalDateTime(endsLocal) ?? ''} />
					<div class="grid gap-4 md:grid-cols-2">
						<Field label={t('gpuReservation.profile')} for="gpu-reservation-flavor" required>
							<SelectInput id="gpu-reservation-flavor" name="flavor_id" bind:value={flavorId} required disabled={loading || bookable.length === 0}>
								<option value="">{t('gpuReservation.selectProfile')}</option>
								{#if gpuFlavors.length}
									<optgroup label={tr('hpc.gpus')}>
										{#each gpuFlavors as flavor (flavor.id)}
											{@const aliases = flavor.gpu_primary_aliases ?? []}
											{@const profileName = aliases[0]?.profile_name}
											{@const gpuCount = aliases.reduce((count, alias) => count + alias.count, 0)}
											<option value={flavor.id}>{profileName} ×{gpuCount} · {consumerFlavorLabel(flavor)}</option>
										{/each}
									</optgroup>
								{/if}
								{#if systemFlavors.length}
									<optgroup label={tr('hpc.systems')}>
										{#each systemFlavors as flavor (flavor.id)}<option value={flavor.id}>{systemSize(flavor.vcpus, flavor.ram)} · {consumerFlavorLabel(flavor)}</option>{/each}
									</optgroup>
								{/if}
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
							<TextInput id="gpu-reservation-name" name="name" dataTourName="" bind:value={instanceName} maxlength={64} />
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
					{#if missingAccess}<p class="text-sm text-state-warning-text">{t('gpuReservation.accessRequired')}</p>{/if}
					<p class="text-sm text-ink-2">{tr('reserve.accountNote')}</p>

					<div class="grid gap-5 xl:grid-cols-2">
						<Field label={t('gpuReservation.start')} for="gpu-reservation-start" required>
							<DateTimePicker id="gpu-reservation-start" minuteStep={RESERVATION_STEP_MS / 60_000} value={startsLocal} min={toLocalDateTime(new Date(legacyMin).toISOString())} max={startMax} onchange={(value) => startsLocal = value} ariaLabel={t('gpuReservation.start')} ariaDescribedby={windowInvalid ? 'gpu-reservation-window-error' : undefined} invalid={windowInvalid} />
						</Field>
						<Field label={t('gpuReservation.end')} for="gpu-reservation-end" required>
							<DateTimePicker id="gpu-reservation-end" minuteStep={RESERVATION_STEP_MS / 60_000} value={endsLocal} min={startsLocal} max={endMax} onchange={(value) => endsLocal = value} ariaLabel={t('gpuReservation.end')} ariaDescribedby={windowInvalid ? 'gpu-reservation-window-error' : undefined} invalid={windowInvalid} />
						</Field>
					</div>
					{#if windowInvalid}<p id="gpu-reservation-window-error" role="alert" class="text-sm text-state-danger-text">{t('gpuReservation.durationError')}</p>{/if}
					{#if bookable.length === 0 && !loading}<Alert tone="warning">{t('gpuReservation.noProfiles')}</Alert>{/if}
					{#if images.length === 0 && !loading}<Alert tone="warning">{t('gpuReservation.noImages')}</Alert>{/if}
					<div class="flex flex-wrap gap-2">
						<Button type="submit" disabled={!canSubmit} ariaBusy={saving}>{editing ? t('gpuReservation.save') : t('gpuReservation.reserve')}</Button>
					</div>
				</form>
			</section>
		{/if}
		{@render reservationList()}
	{/if}
	</div>
	{/if}
	{/if}
</PageShell>

{#snippet headerMenu(close: () => void)}
	<Button variant="ghost" onclick={() => { close(); openPersonalKeys(); }}>{tr('keys.title')}</Button>
{/snippet}

{#snippet tutorialStart()}
	<GpuTutorialStart tour="gpu-reservation" invite={false} />
{/snippet}

{#snippet refreshControl()}
	<AutoRefreshControl bind:active={ar.active} bind:intervalSeconds={ar.intervalSeconds} intervalOptions={ar.intervalOptions} refreshing={loading || refreshing} onManualRefresh={() => void refreshNow()} />
{/snippet}

{#snippet refreshButton()}
	<AutoRefreshControl part="button" bind:active={ar.active} bind:intervalSeconds={ar.intervalSeconds} refreshing={loading || refreshing} onManualRefresh={() => void refreshNow()} />
{/snippet}

{#snippet refreshIntervalControl()}
	<AutoRefreshControl part="interval" bind:active={ar.active} bind:intervalSeconds={ar.intervalSeconds} intervalOptions={ar.intervalOptions} onManualRefresh={() => void refreshNow()} />
{/snippet}

{#snippet reservationList()}
	<section aria-labelledby="gpu-reservations-title" aria-busy={loading || loadingBookingList} class="min-w-0 rounded-lg border border-line bg-surface-base p-4 md:p-6">
		<div class="mb-4 flex flex-wrap items-center justify-between gap-3">
			<div>
				<h2 id="gpu-reservations-title" class="text-lg font-semibold text-ink-0">{t('gpuReservation.reservations')}</h2>
				<p class="mt-1 text-sm text-ink-2">{t('gpuReservation.historyWindow')}</p>
			</div>
			{#if mode !== 'resident'}{@render refreshControl()}{/if}
		</div>
		{#if loading || loadingBookingList}
			<LoadingState variant="surface" label={tc('state.loading')} />
		{:else if reservations.length === 0}
			<p class="text-sm text-ink-2">{t('gpuReservation.empty')}</p>
		{:else}
			<ul class="space-y-3">
				{#each visibleReservations as row (row.reservation_id)}
					<li class="min-w-0 rounded-md border border-line p-4">
						<div class="flex flex-wrap items-start justify-between gap-3">
							<div class="min-w-0">
								<div class="flex flex-wrap items-center gap-2"><Pill tone={row.status === 'active' ? 'success' : row.status === 'failed' ? 'danger' : 'neutral'}>{statusLabel(row.status)}</Pill><span class="font-medium text-ink-0">{gpuLabel(row)}</span>{#if residentName(row.resident_id)}<span class="text-sm text-ink-2">{residentName(row.resident_id)}</span>{/if}</div>
								<p class="mt-2 text-sm tabular-nums text-ink-2">{formatDate(row.starts_at)} – {formatDate(row.ends_at)}</p>
								{#if row.instance_request?.name}<p class="mt-1 text-sm text-ink-2">{row.instance_request.name}</p>{/if}
								{#if row.mode === 'resident' && row.gpu_count > 1}
									<p class="text-sm text-ink-2">{bookingGpuLabels(row)}</p>
								{/if}
								{#if row.booked_by}<p class="mt-1 text-sm text-ink-2">{row.booked_by}</p>{/if}
								{#if bookingResizeNotice(row)}<p class="mt-1 text-sm text-ink-1">{bookingResizeNotice(row)}</p>{/if}
								{#if row.note}<p class="mt-1 break-words text-sm text-ink-1">{row.note}</p>{/if}
								{#if row.mode === 'on_demand' && row.can_manage && row.access?.command}<p class="mt-1 break-all font-mono text-xs text-ink-2">{row.access.command}</p>{/if}
							</div>
							<div class="flex flex-wrap gap-2">
								{#if $canWrite && canExtend(row, now)}<Button variant="secondary" ariaLabel={`${tr('extend.action')} ${row.gpu_profile} ${formatDate(row.starts_at)}`} onclick={() => selectReservation(row.reservation_id, true)}>{tr('extend.action')}</Button>{/if}
								{#if row.mode === 'resident'}
									<Button variant="secondary" ariaLabel={`${tr('reserve.view')} ${gpuLabel(row)} ${formatDate(row.starts_at)}`} onclick={() => selectReservation(row.reservation_id)}>{tr('reserve.view')}</Button>
									{#if $canWrite && row.can_manage && row.status === 'active'}<Button variant="secondary" ariaLabel={`${td('loans.open')} ${gpuLabel(row)} ${formatDate(row.starts_at)}`} onclick={() => selectReservation(row.reservation_id)}>{td('loans.open')}</Button>{/if}
									{#if $canWrite && residentMutationLevel(row, now) === 1}<Button variant="danger-outline" ariaLabel={`${tr('reserve.finishNow')} ${gpuLabel(row)} ${formatDate(row.starts_at)}`} onclick={() => void finishResident(row)}>{tr('reserve.finishNow')}</Button>{/if}
								{:else if row.can_manage && row.status !== 'cancelled'}
									<Button variant="secondary" ariaLabel={`${tr('access.details')} ${gpuLabel(row)} ${formatDate(row.starts_at)}`} onclick={() => selectReservation(row.reservation_id)}>{tr('access.details')}</Button>
								{/if}
								{#if row.instance_id && row.mode === 'on_demand' && row.can_manage}<Button variant="secondary" ariaLabel={`${t('gpuReservation.openInstance')} ${row.instance_request?.name ?? row.instance_id}`} onclick={() => openInstance(row.instance_id!)}>{t('gpuReservation.openInstance')}</Button>{/if}
								{#if $canWrite && row.mode === 'on_demand' && row.can_manage && ['scheduled', 'waiting_capacity'].includes(row.status)}
									<Button variant="subtle" ariaLabel={`${t('gpuReservation.edit')} ${gpuLabel(row)} ${formatDate(row.starts_at)}`} onclick={() => editReservation(row)}>{t('gpuReservation.edit')}</Button>
									<Button variant="danger-outline" ariaLabel={`${tc('actions.cancel')} ${gpuLabel(row)} ${formatDate(row.starts_at)}`} onclick={() => void updateStatus(row, 'cancel')}>{tc('actions.cancel')}</Button>
								{:else if $canWrite && row.mode === 'on_demand' && row.can_manage && ['active', 'starting'].includes(row.status) && Date.parse(row.starts_at) <= Date.now()}
									<Button variant="danger-outline" ariaLabel={`${t('gpuReservation.finish')} ${gpuLabel(row)} ${formatDate(row.starts_at)}`} onclick={() => void updateStatus(row, 'finish')}>{t('gpuReservation.finish')}</Button>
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
{/snippet}

{#if bookingDraft || selected?.mode === 'resident'}
	{#key selectedId ?? bookingDraft}
		<GpuResidentReservationForm
			quota={bookingQuota}
			{residents}
			leadMinutes={settings?.on_demand_lead_minutes}
			reservations={residentReservations}
			{keypairs}
			registeredKeys={keyRegistry?.keys ?? []}
			onopenkeys={openPersonalKeys}
			onkeyregistered={recordRegisteredKey}
			editing={selected}
			draft={bookingDraft}
			loading={loading || keysLoading}
			{now}
			{timezone}
			{statusLabel}
			onsaved={async () => { closeBooking(); await loadData(); }}
			oncancel={closeBooking}
			{vpnResidents}
			onopenvpn={openVpn}
			onextended={() => refreshBookings()}
			{extending}
			gpuModels={(residentId) => measurements.readings.get(residentId)?.gpu_models}
		/>
	{/key}
{:else if selected?.can_manage}
	<Modal open={true} onClose={closeBooking} ariaLabel={tr('access.title')}>
		<GpuAccessPanel reservation={selected} instanceName={selected.instance_request?.name ?? undefined} {statusLabel} {now} onclose={closeBooking} onopeninstance={openInstance} onextended={() => refreshBookings()} {extending} />
	</Modal>
{/if}

{#if keysDialogOpen}
	<GpuSshKeysDialog
		keypairs={keypairs}
		registry={keyRegistry}
		loading={keysLoading}
		loadFailed={keysLoadFailed}
		onclose={() => (keysDialogOpen = false)}
		onreload={loadPersonalKeys}
		onadded={recordRegisteredKey}
		onremoved={removeRegisteredKey}
	/>
{/if}

{#if residentDetailId}
	<SlidePanel closePlacement="overlay" onClose={closeResidentDetail} ariaLabel={td('detail.title')}>
		{#key residentDetailId}
			<GpuResidentDetail residentId={residentDetailId} inPanel onpowerchanged={() => void refreshBookings(true)} />
		{/key}
	</SlidePanel>
{/if}

<style>
	@media (width < 48rem) {
		#gpu-panel-reservations.resident-schedule > :global(:not(:last-child)) { margin-block-end: 0.5rem; }
	}
	.server-clock { display: flex; flex-direction: column; align-items: flex-end; line-height: 1.15; white-space: nowrap; font-variant-numeric: tabular-nums; }
	.server-clock-label { font-size: var(--type-support); color: var(--color-ink-2); }
	.server-clock-time { font-size: 1.5rem; font-weight: 700; color: var(--color-ink-0); }
</style>
