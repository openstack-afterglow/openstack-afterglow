import { ApiError } from '$lib/api/errors';
import type {
	GpuGithubKeys, GpuReservation, GpuReservationSettings, HistoryMetricKey, HistoryResponse, HistorySeries, OwnGpuReservation, ReservationSshAccess, ResidentInstance, ResidentLaneMetrics, ResidentPhase, ResidentStatus,
	ReservationExtensionOptions,
} from '$lib/types/gpuReservation';
import type { VpnOverview } from '$lib/types/gpuVpn';
import type { DisconnectPreview, DisconnectStatus } from '$lib/types/residentLeave';
import type { ProtectionEntry, ProtectionOptions, ProtectionPlan, QuotaRow, RemovalPreview } from '$lib/types/residentProtection';
import { MAX_RESERVATION_MS } from '$lib/utils/gpuReservationWindow';
import type { HighPerformanceRule } from '$lib/utils/highPerformance';
import type { MockupProfileId } from './contracts';
import { mockGpuPackages, type ExampleInstance } from './gpuPackages';
import { getMockupRevision, getMockupState } from './state';

// Explicit tutorial example data. Nothing here is ever sent to a real server.
const BASE = '/api/v1/gpu-reservations';
const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const PROFILE = 'A10';
/** How long each creation step of the example takes, so that the progress can be watched. */
const STEPS: readonly { phase: ResidentPhase; status: string; until: number }[] = [
	{ phase: 'queued', status: 'pending', until: 4000 },
	{ phase: 'creating', status: 'provisioning', until: 9000 },
	{ phase: 'booting', status: 'starting', until: 15_000 },
	{ phase: 'ssh', status: 'starting', until: 21_000 },
];

interface Kept { snapshots: number; backups: number }
interface Example {
	id: string; name: string; created: number; ip: string | null; inside: string; vpn: boolean; linked: boolean;
	state: 'ready' | 'creating' | 'stuck' | 'failed'; project: string; disk: number; kept: Kept | null;
}
interface Booking { id: string; resident: string; user: string; start: number; end: number; mine: boolean; status?: string; note: string | null; added?: { fingerprint: string; github?: string; at: number }[] }
interface MockLoan { id: string; volume: string; name: string; size: number; created: number; made: boolean; released: boolean }
interface Store { revision: number; examples: Example[]; bookings: Booking[]; loans: MockLoan[]; downloaded: boolean; disconnected: Map<string, DisconnectStatus> }

let store: Store | null = null;

function data(): Store {
	if (store?.revision === getMockupRevision()) return store;
	const now = Date.now();
	const slot = Math.floor(now / (15 * MINUTE)) * 15 * MINUTE;
	const example = (id: string, over: Partial<Example>): Example => ({
		id: `mock-resident-${id}`, name: `gpu-lab-${id}`, created: now - 72 * HOUR, ip: null, inside: `10.0.0.${40 + Number(id)}`, vpn: false,
		linked: false, state: 'ready', project: 'mock-admin-project', disk: 160, kept: null, ...over,
	});
	store = {
		revision: getMockupRevision(), downloaded: false, loans: [], disconnected: new Map(),
		examples: [
			example('1', { ip: '203.0.113.21', kept: { snapshots: 3, backups: 2 } }),
			example('2', { vpn: true }),
			example('3', { ip: '203.0.113.23', created: now - 40 * MINUTE, state: 'stuck' }),
			example('4', { ip: '203.0.113.24', linked: true, state: 'failed' }),
		],
		// The first instance stays free from now on: the booking tutorial accepts the time that the form suggests.
		bookings: [
			{ id: 'mock-booking-1', resident: 'mock-resident-1', user: 'alex', start: slot - 5 * HOUR, end: slot - 2 * HOUR, mine: false, note: null },
			{ id: 'mock-booking-2', resident: 'mock-resident-2', user: 'demo-user', start: slot - HOUR, end: slot + 4 * HOUR, mine: true, note: null },
			{ id: 'mock-booking-3', resident: 'mock-resident-2', user: 'sam', start: slot + 6 * HOUR, end: slot + 9 * HOUR, mine: false, note: null },
		],
	};
	return store;
}

function progress(example: Example, now: number): { phase: ResidentPhase; status: string; code: string | null } {
	switch (example.state) {
		case 'ready': return { phase: 'ready', status: 'ready', code: null };
		case 'stuck': return { phase: 'ssh', status: 'starting', code: 'gpu_resident_management_ssh_unavailable' };
		case 'failed': return { phase: 'booting', status: 'error', code: 'gpu_resident_instance_not_active' };
		case 'creating': {
			const step = STEPS.find((entry) => now - example.created < entry.until);
			return step ? { phase: step.phase, status: step.status, code: step.phase === 'ssh' ? 'gpu_resident_management_ssh_unavailable' : null }
				: { phase: 'ready', status: 'ready', code: null };
		}
	}
}

const PROTECTION: ProtectionOptions = {
	defaults: { snapshot_daily: 3, backup_weekly: 2 }, window: { start: '07:00', end: '23:00', timezone: 'Asia/Seoul' },
};

function kept(value: unknown): Kept {
	const raw = (value ?? {}) as Record<string, unknown>;
	const count = (key: string): number => typeof raw[key] === 'number' ? raw[key] : 0;
	return { snapshots: count('snapshot_daily'), backups: count('backup_weekly') };
}

function protection(example: Example, now: number): ProtectionEntry {
	const lane = (count: number, hours: number) => count ? {
		enabled: true, keep_daily: count, keep_weekly: 0, keep_monthly: 0, next_run_at: new Date(now + hours * HOUR).toISOString(),
		waiting: false, running: false, last_run_at: null, last_status: null, last_error_code: null,
	} : null;
	return {
		resident_id: example.id, name: example.name, project_id: example.project, status: progress(example, now).status,
		state: example.kept ? 'on' : 'off', error_code: null,
		snapshot: lane(example.kept?.snapshots ?? 0, 20), backup: lane(example.kept?.backups ?? 0, 70),
	};
}

/** The example project always has room, so that the tutorial can be finished. */
function protectionPlan(payload: Record<string, unknown>): ProtectionPlan {
	const { snapshots, backups } = kept(payload);
	const disk = typeof payload.new_disk_gb === 'number' ? payload.new_disk_gb : 160;
	const row = (resource: QuotaRow['resource'], limit: number, needed: number): QuotaRow => ({ resource, limit, used: 0, other_policies: 0, needed, spare: 0, fits: true });
	return {
		projects: [{ project_id: 'mock-admin-project', fits: true, rows: [
			row('snapshots', 80, snapshots), row('gigabytes', 50_000, snapshots * disk), row('backups', 40, backups), row('backup_gigabytes', 150_000, backups * disk),
		] }],
		refused: [], fits: true,
	};
}

function removalPreview(example: Example): RemovalPreview {
	return {
		project_id: example.project, confirmation_name: example.name, can_delete_disk: !example.linked,
		kept_name: `${example.name}-boot-removed`, boot_volume: { id: `${example.id}-boot`, name: `${example.name}-boot`, size_gb: example.disk },
		snapshots: [], backups: [], can_delete_instance: !example.linked, delete_blocker: null, local_disk: false,
	};
}

/** Only the state of the example decides; the bookings of the example block it like real ones. */
function disconnectPreview(example: Example, now: number): DisconnectPreview {
	const bookings = data().bookings.filter((booking) => booking.resident === example.id && ['active', 'scheduled'].includes(bookingStatus(booking, now)));
	return {
		resident_id: example.id, kind: example.linked ? 'linked' : 'managed', confirmation_name: example.name, disconnecting: false,
		reachable: true, error_code: null, can_abandon: false, blockers: bookings.length ? ['bookings'] : [],
		management_account: 'afterglow-admin', management: 'delete', management_reason: null, accounts: ['ag-alex'], logins: ['ubuntu'],
		login_user: 'ubuntu', needs_key: false, private_only: example.vpn, shared_volumes: false, packages: false, cleanup_command: '',
		bookings: bookings.map((booking) => ({
			id: booking.id, user: booking.user, status: bookingStatus(booking, now), access_open: booking.start <= now,
			starts_at: new Date(booking.start).toISOString(), ends_at: new Date(booking.end).toISOString(),
		})),
	};
}

function disconnectResult(name: string, deleteHomes: boolean): DisconnectStatus {
	const home = { what: 'home', name: 'ag-alex' };
	return {
		state: 'done', error_code: null, name, step: null, abandoned: false, server_missing: false, cloud_left: false, ended_at: new Date().toISOString(),
		report: {
			removed: [{ what: 'account', name: 'ag-alex' }, { what: 'sshd_config', name: null }, { what: 'access_state', name: null }, ...(deleteHomes ? [home] : [])],
			kept: deleteHomes ? [] : [{ ...home, path: '/home/afterglow-kept/ag-alex.1001' }], logins: ['ubuntu'], management: 'delete', reason: null,
		},
	};
}

/** The package examples only need to know which instances exist and who has booked them. */
function packageInstances(now: number): ExampleInstance[] {
	return data().examples.map((example) => {
		const booked = data().bookings.filter((row) => row.resident === example.id && row.end > now && bookingStatus(row, now) !== 'cancelled');
		return {
			id: example.id, name: example.name, status: progress(example, now).status, linked: example.linked, mine: booked.some((row) => row.mine),
			bookings: booked.filter((row) => row.start <= now).map((row) => ({
				id: row.id, user: row.user, status: bookingStatus(row, now), starts_at: new Date(row.start).toISOString(), ends_at: new Date(row.end).toISOString(),
			})),
		};
	});
}

function opensSsh(group: ReturnType<typeof getMockupState>['securityGroups'][number]): boolean {
	return group.rules.some((rule) => rule.direction === 'ingress' && rule.protocol === 'tcp' && rule.port_range_min === 22);
}

function instance(example: Example, now: number): ResidentInstance {
	const state = progress(example, now);
	return {
		resident_id: example.id, name: example.name, gpu_profile: PROFILE, gpu_count: 1, status: state.status, ready: state.status === 'ready',
		project_id: example.project, instance_id: state.phase === 'queued' || state.phase === 'creating' ? null : `${example.id}-server`,
		management: example.linked ? 'linked' : 'managed', ssh_user: 'afterglow-admin', instance_name: example.name,
		floating_ip: example.ip ?? example.inside, private_only: example.ip === null,
		flavor_id: 'mock-flavor-gpu', image_id: 'fixture-image-ubuntu', network_id: 'mock-net-private', boot_volume_size_gb: example.disk,
		last_error_code: state.code,
	};
}

function bookingStatus(booking: Booking, now: number): string {
	return booking.status ?? (now >= booking.end ? 'completed' : now >= booking.start ? 'active' : 'scheduled');
}

/** An added key of the example takes a few seconds to reach the server, so that both states can be seen. */
function sshAccess(booking: Booking, status: string, now: number): ReservationSshAccess {
	const added = booking.added ?? [];
	const latest = added.at(-1);
	return {
		method: 'key',
		keys: [
			{ key_type: 'ssh-ed25519', fingerprint: 'SHA256:ExampleBookingKeyExampleBookingKeyExample00' },
			...added.map((key) => ({
				key_type: 'ssh-ed25519', fingerprint: key.fingerprint,
				added: { source: key.github ? 'github' as const : 'pasted' as const, github_login: key.github, added_at: new Date(key.at).toISOString() },
			})),
		],
		...(latest && { update: { state: status !== 'active' ? 'scheduled' as const : now - latest.at < 5000 ? 'pending' as const : 'applied' as const, error_code: null } }),
	};
}

function reservation(booking: Booking, now: number): GpuReservation {
	const example = data().examples.find((entry) => entry.id === booking.resident);
	const status = bookingStatus(booking, now);
	const host = example?.ip ?? example?.inside ?? '';
	return {
		reservation_id: booking.id, mode: 'resident', resident_id: booking.resident, gpu_profile: PROFILE, gpu_count: 1, gpu_indices: null,
		starts_at: new Date(booking.start).toISOString(), ends_at: new Date(booking.end).toISOString(), note: booking.note, booked_by: booking.user,
		status, revision: `mock-${booking.end}`, instance_id: null, instance_request: null, last_error_code: null, running_after_end: false,
		can_manage: booking.mine,
		ssh_access: booking.mine ? sshAccess(booking, status, now) : null,
		access: booking.mine
			? { user: booking.user, host, internal_ip: example?.inside ?? null, command: status === 'active' ? `ssh ${booking.user}@${host}` : null } : null,
	};
}

function residentStatus(example: Example, now: number): ResidentStatus {
	const row = instance(example, now);
	const { phase } = progress(example, now);
	const open = data().bookings.filter((booking) => booking.resident === example.id && bookingStatus(booking, now) !== 'cancelled' && booking.end > now)
		.map((booking) => ({
			reservation_id: booking.id, user: booking.user, status: bookingStatus(booking, now), gpu_indices: null,
			starts_at: new Date(booking.start).toISOString(), ends_at: new Date(booking.end).toISOString(),
		}));
	const stopped = row.status === 'error';
	return {
		...row, phase, created_at: new Date(example.created).toISOString(), changed_at: new Date(now - 20_000).toISOString(),
		check: { checked_at: new Date(now - (stopped ? 5 * HOUR : 20_000)).toISOString(), state: stopped ? 'stopped' : 'current' },
		ssh: row.status === 'ready' ? 'ok' : phase === 'ssh' ? 'failed' : stopped ? 'unknown' : 'waiting',
		fixed_ip: example.inside, access_mode: example.ip ? 'public' : 'private',
		bookings: {
			current: open.filter((booking) => booking.status === 'active'),
			next: open.find((booking) => booking.status === 'scheduled') ?? null, count: open.length,
		},
		resize: null, volumes: { total: example.id === 'mock-resident-1' ? 1 : 0, working: 0, failed: 0 },
		vpn: { enabled: example.vpn, gateway: example.vpn ? 'ready' : null, last_error_code: null },
	};
}

function vpn(profile: MockupProfileId, now: number): VpnOverview {
	const { bookings, examples, downloaded } = data();
	const mine = bookings.filter((booking) => booking.mine && ['active', 'scheduled'].includes(bookingStatus(booking, now)));
	const residents = examples.filter((example) => example.state === 'ready').map((example) => {
		const own = mine.filter((booking) => booking.resident === example.id);
		const active = own.some((booking) => bookingStatus(booking, now) === 'active');
		return {
			resident_id: example.id, name: example.name, ready: true, enabled: example.vpn, required: example.vpn, manager_enabled: false, ports: [],
			gateway_id: example.vpn ? 'mock-vpn-gateway' : null, network_known: true,
			access: active ? 'active' as const : own.length ? 'scheduled' as const : null,
			address: own.length ? example.inside : null, ssh_command: active ? `ssh demo-user@${example.inside}` : null,
		};
	});
	const chosen = residents.filter((row) => row.enabled && row.access).map((row) => row.resident_id);
	return {
		available: true, private_only_available: true, can_manage: profile === 'admin', residents,
		gateways: [{
			gateway_id: 'mock-vpn-gateway', state: 'ready', last_error_code: null, unused: false,
			profile: chosen.length
				? { state: 'ready', last_error_code: null, resident_ids: chosen, active: true, can_download: !downloaded, downloaded, file_outdated: false } : null,
		}],
	};
}

function metrics(params: URLSearchParams, now: number): { from: string; to: string; step_s: number; lanes: ResidentLaneMetrics[] } {
	const from = Date.parse(params.get('from') ?? '') || now - HOUR;
	const to = Math.min(Date.parse(params.get('to') ?? '') || now, now);
	const step = Math.max(60, Math.ceil((to - from) / 1000 / 60));
	const last = Math.max(0, Math.floor((to - from) / 1000 / step));
	const series = (base: number, swing: number) => ({
		unit: 'percent', status: 'ok',
		series: Array.from({ length: last + 1 }, (_, index) => ({ ts: Math.floor(to / 1000) - (last - index) * step, value: Math.max(0, base + swing * Math.sin(index / 3)) })),
	});
	return {
		from: new Date(from).toISOString(), to: new Date(to).toISOString(), step_s: step,
		lanes: data().examples.filter((example) => example.state === 'ready').map((example) => ({
			resident_id: example.id, name: example.name, gpu_profile: PROFILE, gpu_count: 1, status: 'ready',
			metrics: { gpu_util: series(62, 18), gpu_mem: series(48, 6), cpu: series(31, 9), memory: series(40, 4) },
		})),
	};
}

/** Base value and swing of each measurement. A virtual machine has no sensors of its own, so those are not provided. */
const HISTORY: Partial<Record<HistoryMetricKey, [unit: string, base: number, swing: number]>> = {
	gpu_util: ['%', 62, 30], gpu_mem: ['%', 48, 6], gpu_mem_used: ['B', 11.5 * 1024 ** 3, 1.5 * 1024 ** 3], gpu_mem_total: ['B', 24 * 1024 ** 3, 0],
	gpu_power: ['W', 105, 35], gpu_power_limit: ['W', 150, 0], gpu_temp: ['°C', 58, 9], gpu_clock: ['MHz', 1410, 160], gpu_mem_clock: ['MHz', 6251, 0],
	gpu_throttle: ['%', 4, 4], cpu: ['%', 31, 9], memory: ['%', 40, 4], disk_usage: ['%', 53, 1], disk_read: ['B/s', 40e6, 40e6], disk_write: ['B/s', 25e6, 20e6],
	network_rx: ['B/s', 12e6, 9e6], network_tx: ['B/s', 5e6, 4e6], load: ['', 3.2, 1.4],
};

function history(params: URLSearchParams, now: number): HistoryResponse {
	const step = Number(params.get('step')) || 300;
	const start = Math.floor(Date.parse(params.get('from') ?? '') / 1000 / step) * step;
	const count = Math.max(0, Math.ceil((Math.min(Date.parse(params.get('to') ?? ''), now) / 1000 - start) / step));
	const keys = (params.get('metrics') ?? '').split(',') as HistoryMetricKey[];
	const wanted = params.get('resident_id');
	const series = (key: HistoryMetricKey): HistorySeries => {
		const shape = HISTORY[key];
		if (!shape) return { unit: '', status: 'not_provided', values: [] };
		const [unit, base, swing] = shape;
		const values = Array.from({ length: count }, (_, index) => {
			const hours = (start + index * step) / 3600;
			// Every fourth day the collection pauses for three hours: a gap, not a zero.
			return Math.floor(hours) % 96 >= 90 && Math.floor(hours) % 96 < 93 ? null : Math.round((base + swing * Math.sin(hours / 2.5) * Math.cos(hours / 9)) * 10) / 10;
		});
		return { unit, status: values.some((value) => value !== null) ? 'available' : 'not_collected', values };
	};
	return {
		start, step_s: step, count,
		lanes: data().examples.filter((example) => example.state === 'ready' && (!wanted || example.id === wanted)).map((example) => ({
			resident_id: example.id, gpu_count: 1, gpu_models: {}, gpu_metrics: {}, metrics: Object.fromEntries(keys.map((key) => [key, series(key)])),
		})),
	};
}

export function mockGpuReservations(method: string, path: string, params: URLSearchParams, body: unknown, profile: MockupProfileId): unknown | undefined {
	if (path !== BASE && !path.startsWith(`${BASE}/`)) return undefined;
	const now = Date.now();
	const current = data();
	const manager = profile === 'admin';
	const payload = (body ?? {}) as Record<string, unknown>;
	const text = (key: string): string => {
		const value = payload[key];
		return typeof value === 'string' ? value : '';
	};
	const requireManager = (): void => { if (!manager) throw new ApiError(403, 'domain_manager_required'); };

	if (method === 'GET' && path === `${BASE}/booking-quota`) {
		const ends = current.bookings.filter((row) => row.mine && row.end > now && bookingStatus(row, now) !== 'cancelled').map((row) => row.end);
		return { used: ends.length, limit: 4, next_release_at: ends.length ? new Date(Math.min(...ends)).toISOString() : null, next_available_at: null };
	}
	if ((method === 'GET' || method === 'PUT') && path === `${BASE}/settings/booking-access-window`) {
		requireManager();
		return {
			pre_enabled: true, pre_minutes: 15, post_enabled: true, post_minutes: 15,
			...(method === 'PUT' ? payload : {}), post_available: true,
		};
	}
	if (method === 'GET' && path === `${BASE}/settings/booking-quota`) {
		requireManager();
		return { default_limit: null, system_default: 4, users: [] };
	}
	if (method === 'GET' && path === `${BASE}/settings`) {
		return {
			domain_id: 'mock-domain', mode: 'resident', can_manage: manager,
			...(manager ? { management_account: 'afterglow-admin', management_public_key: 'ssh-ed25519 EXAMPLE afterglow-example' } : {}),
			resident_instances: current.examples.map((example) => instance(example, now)),
		} satisfies GpuReservationSettings;
	}
	if (method === 'GET' && path === `${BASE}/high-performance`) {
		return {
			min_vcpus: 12, over_ram_gib: 32, enforced: true, max_hours: MAX_RESERVATION_MS / HOUR, mode: 'resident', can_manage: manager,
			// Without a GPU the examples offer ordinary sizes only.
			...(params.has('vcpus') ? { qualifies: false } : {}),
		} satisfies HighPerformanceRule;
	}
	if (method === 'GET' && path === `${BASE}/capacity`) {
		return {
			domain_id: 'mock-domain', control_scope: 'afterglow', state: 'ready', policy_ready: true,
			profiles: [{
				name: PROFILE, resource_class: 'CUSTOM_A10', policy_ready: true, domain_limit: 8, domain_in_use: 4, domain_available: 4,
				project_limit: 8, project_in_use: 4, project_available: 4,
			}],
		};
	}
	const [, loanResident, loanId] = path.match(/^\/api\/v1\/gpu-reservations\/resident-instances\/([^/]+)\/volumes\/loans(?:\/([^/]+))?(?:\/release)?$/) ?? [];
	if (loanResident) {
		const running = current.bookings.some((row) => row.mine && row.resident === loanResident && bookingStatus(row, now) === 'active');
		const steps = (loan: MockLoan): string => {
			if (loan.released) return 'returned';
			const age = now - loan.created;
			return loan.made && age < 3000 ? 'new' : age < 5000 ? 'out_accept_pending' : age < 8000 ? 'mount' : 'mounted';
		};
		const view = (loan: MockLoan) => ({
			id: loan.id, volume_id: loan.volume, name: loan.name, size_gb: loan.size, source_project_id: 'mock-project', step: steps(loan), direct: false, initialize: loan.made && steps(loan) !== 'mounted',
			mount_path: steps(loan) === 'mounted' ? `/mnt/afterglow/demo-user/${loan.id}/${loan.name}` : null, home_path: steps(loan) === 'mounted' ? `~/data/${loan.name}` : null,
			release_requested: loan.released, last_error_code: null, is_owner: true,
		});
		if (method === 'GET') return { loans: current.loans.map(view), can_borrow: running, same_project: false, shared_writes: false };
		if (path.endsWith('/release')) {
			const loan = current.loans.find((row) => row.id === loanId);
			if (!loan) throw new ApiError(404, 'gpu_volume_loan_not_found');
			loan.released = true;
			return view(loan);
		}
		if (!running) throw new ApiError(409, 'gpu_resident_volume_active_booking_required');
		if (payload.accept_transfer !== true) throw new ApiError(409, 'gpu_volume_loan_transfer_consent');
		const picked = getMockupState().volumes.find((row) => row.id === text('volume_id'));
		if (loanId !== 'new' && !picked) throw new ApiError(404, 'gpu_volume_loan_not_found');
		const number = current.loans.length + 1;
		const loan: MockLoan = {
			id: `mock-loan-${number}`, volume: picked?.id ?? `mock-new-volume-${number}`, name: picked?.name ?? text('name').trim(),
			size: picked?.size ?? (Number(payload.size_gb) || 10), created: now, made: !picked, released: false,
		};
		current.loans.unshift(loan);
		return view(loan);
	}
	if (method === 'GET' && path === `${BASE}/keys`) return { keys: [], limit: 10 };
	if (method === 'GET' && path === `${BASE}/github-accounts`) return { accounts: [] };
	if (method === 'POST' && path === `${BASE}/github-accounts`) {
		return {
			id: 1, login: text('username'), skipped: [], saved: true,
			keys: [{ key_type: 'ssh-ed25519', fingerprint: 'SHA256:EXAMPLEafterglowTutorialKey', comment: null }],
		} satisfies GpuGithubKeys;
	}
	if (method === 'GET' && path === `${BASE}/vpn`) return vpn(profile, now);
	if (method === 'GET' && path === `${BASE}/resident-metrics`) return metrics(params, now);
	if (method === 'GET' && path === `${BASE}/resident-metrics/history`) return history(params, now);
	if (method === 'GET' && path === BASE) {
		const from = Date.parse(params.get('from') ?? '') || 0;
		const to = Date.parse(params.get('to') ?? '') || Infinity;
		return { items: current.bookings.filter((booking) => booking.end > from && booking.start < to).map((booking) => reservation(booking, now)), next_cursor: null };
	}
	if (method === 'GET' && path === `${BASE}/resident-instances/status`) {
		requireManager();
		return { observed_at: new Date(now).toISOString(), residents: current.examples.map((example) => residentStatus(example, now)) };
	}
	if (method === 'GET' && path === `${BASE}/resident-instances/preflight`) {
		requireManager();
		return {
			limit_reached: false, limit: 32, default_always_attached: false, instance_ssh: params.get('instance_id') ? 'open' : null,
			security_groups: getMockupState().securityGroups.map((group) => ({
				id: group.id, name: group.name,
				ssh: opensSsh(group) ? 'open' : 'closed',
			})),
		};
	}
	if (method === 'GET' && path === `${BASE}/resident-instances/preflight/private-only`) {
		requireManager();
		const chosen = params.getAll('security_group');
		const open = getMockupState().securityGroups.some((group) => chosen.includes(group.name) && opensSsh(group));
		return { checked: true, refusal: open ? 'gpu_vpn_security_group_open' : null };
	}
	if (path === `${BASE}/resident-protection` && method === 'GET') {
		requireManager();
		return { ...PROTECTION, residents: current.examples.filter((example) => !example.linked).map((example) => protection(example, now)) };
	}
	if (path === `${BASE}/resident-protection/plan` && method === 'POST') {
		requireManager();
		return protectionPlan(payload);
	}
	const packages = mockGpuPackages(method, path, params, payload, manager, packageInstances(now), now);
	if (packages !== undefined) return packages;
	const removalId = path.match(/^\/api\/v1\/gpu-reservations\/resident-instances\/([^/]+)\/removal$/)?.[1];
	const leaving = removalId && current.examples.find((example) => example.id === decodeURIComponent(removalId));
	if (leaving && method === 'GET') {
		requireManager();
		return removalPreview(leaving);
	}
	if (method === 'POST' && path === `${BASE}/resident-instances`) {
		requireManager();
		const id = text('resident_id');
		const linked = payload.management === 'linked';
		const name = linked ? getMockupState().instances.find((row) => row.id === text('instance_id'))?.name ?? 'linked-instance' : text('name');
		if (!id || !name) throw new ApiError(422, 'gpu_resident_name_required');
		if (current.examples.some((example) => example.name === name && example.id !== id)) throw new ApiError(409, 'gpu_resident_name_taken');
		if (!current.examples.some((example) => example.id === id)) {
			const suffix = 30 + current.examples.length;
			const inside = payload.vpn_only === true;
			current.examples.push({
				id, name, created: now, ip: inside ? null : `203.0.113.${suffix}`, inside: `10.0.0.${suffix}`, vpn: inside, linked, state: 'creating',
				project: 'mock-admin-project', disk: typeof payload.boot_volume_size_gb === 'number' ? payload.boot_volume_size_gb : 160,
				kept: payload.protection ? kept(payload.protection) : null,
			});
		}
		return instance(current.examples.find((example) => example.id === id)!, now);
	}
	const [, residentId, way] = path.match(/^\/api\/v1\/gpu-reservations\/resident-instances\/([^/]+)(\/delete|\/disconnect|\/disconnect\/status)?$/) ?? [];
	const chosen = residentId ? current.examples.find((example) => example.id === decodeURIComponent(residentId)) : undefined;
	if (residentId && way === '/disconnect/status' && method === 'GET') {
		requireManager();
		const result = current.disconnected.get(decodeURIComponent(residentId));
		if (result) return result;
		if (!chosen) throw new ApiError(404, 'gpu_resident_not_found');
		return { state: 'none', error_code: null, name: chosen.name, step: null, report: null } satisfies DisconnectStatus;
	}
	if (residentId && way === '/disconnect' && ['GET', 'POST'].includes(method)) {
		requireManager();
		if (!chosen) throw new ApiError(404, 'gpu_resident_not_found');
		const preview = disconnectPreview(chosen, now);
		if (method === 'GET') return preview;
		if (preview.blockers.length) throw new ApiError(409, 'gpu_resident_disconnect_bookings');
		current.examples = current.examples.filter((example) => example !== chosen);
		current.disconnected.set(chosen.id, disconnectResult(chosen.name, payload.delete_homes === true));
		return { ...instance(chosen, now), status: 'disconnecting', ready: false } satisfies ResidentInstance;
	}
	if (residentId && way === '/delete' && method === 'POST') {
		requireManager();
		if (!chosen) throw new ApiError(404, 'gpu_resident_not_found');
		if (chosen.linked) throw new ApiError(409, 'gpu_resident_external_unsupported');
		current.examples = current.examples.filter((example) => example !== chosen);
		return {
			...instance(chosen, now), status: 'removing', ready: false,
			removal: { delete_boot_disk: payload.delete_boot_disk === true, deletes_instance: true, boot_volume_id: `${chosen.id}-boot`, requested_at: new Date(now).toISOString() },
		} satisfies ResidentInstance;
	}
	if (method === 'POST' && path === `${BASE}/resident`) {
		const id = text('reservation_id');
		const start = Date.parse(text('starts_at'));
		const end = Date.parse(text('ends_at'));
		const resident = text('resident_id');
		if (!id || !Number.isFinite(start) || !Number.isFinite(end)) throw new ApiError(422, 'gpu_reservation_window_invalid');
		if (current.bookings.some((booking) => booking.id !== id && booking.resident === resident && booking.start < end && booking.end > start
			&& bookingStatus(booking, now) !== 'cancelled')) throw new ApiError(409, 'gpu_resident_window_taken');
		if (!current.bookings.some((booking) => booking.id === id)) {
			current.bookings.push({ id, resident, user: 'demo-user', start, end, mine: true, note: text('note') || null });
		}
		return reservation(current.bookings.find((booking) => booking.id === id)!, now);
	}
	const [, bookingId, action] = path.match(/^\/api\/v1\/gpu-reservations\/([^/]+)(?:\/(cancel|finish|extension|keys))?$/) ?? [];
	const booking = bookingId ? current.bookings.find((row) => row.mine && row.id === decodeURIComponent(bookingId)) : undefined;
	if (bookingId && method === 'GET' && !action) {
		if (!booking) throw new ApiError(404, 'gpu_reservation_not_found');
		const required = current.examples.find((example) => example.id === booking.resident)?.vpn ?? false;
		return { ...reservation(booking, now), vpn_required: required } satisfies OwnGpuReservation;
	}
	if (booking && action === 'extension') {
		const longest = booking.start + MAX_RESERVATION_MS;
		const next = Math.min(...current.bookings.filter((row) => row.resident === booking.resident && row.start >= booking.end
			&& bookingStatus(row, now) !== 'cancelled').map((row) => row.start), longest);
		if (method === 'GET') {
			return {
				reservation_id: booking.id, starts_at: new Date(booking.start).toISOString(), ends_at: new Date(booking.end).toISOString(),
				latest_ends_at: new Date(next).toISOString(), limit: next < longest ? 'next_booking' : 'max_length', max_hours: MAX_RESERVATION_MS / HOUR,
				extendable: next > booking.end, blocked_code: next > booking.end ? null : 'gpu_resident_window_taken', extension: null,
			} satisfies ReservationExtensionOptions;
		}
		const end = Date.parse(text('ends_at'));
		if (!(end >= booking.end)) throw new ApiError(409, 'gpu_reservation_extension_not_later');
		if (end > next) throw new ApiError(409, 'gpu_resident_window_taken');
		booking.end = end;
		return reservation(booking, now);
	}
	if (booking && method === 'POST' && action === 'keys') {
		if (booking.end <= now) throw new ApiError(409, 'gpu_booking_keys_ended');
		const added = (booking.added ??= []);
		added.push({ fingerprint: `SHA256:ExampleAddedKeyExampleAddedKeyExampleAdd${String(added.length + 1).padStart(3, '0')}`, github: text('github_username') || undefined, at: now });
		return reservation(booking, now);
	}
	if (booking && method === 'POST' && action) {
		// As on the server: a booking cancelled before its start is gone, one that had started ends now.
		if (action === 'cancel' && booking.start > now) {
			const answer = { ...reservation(booking, now), status: 'cancelled' };
			current.bookings = current.bookings.filter((row) => row !== booking);
			return answer;
		}
		booking.status = action === 'cancel' ? 'cancelled' : 'completed';
		booking.end = Math.min(booking.end, now);
		return reservation(booking, now);
	}
	return undefined;
}
