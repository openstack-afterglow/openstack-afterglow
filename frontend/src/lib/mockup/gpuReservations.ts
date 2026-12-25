import { ApiError } from '$lib/api/errors';
import type {
	GpuGithubKeys, GpuReservation, GpuReservationSettings, OwnGpuReservation, ResidentInstance, ResidentLaneMetrics, ResidentPhase, ResidentStatus,
} from '$lib/types/gpuReservation';
import type { VpnOverview } from '$lib/types/gpuVpn';
import type { MockupProfileId } from './contracts';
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

interface Example {
	id: string; name: string; created: number; ip: string | null; inside: string; vpn: boolean; linked: boolean;
	state: 'ready' | 'creating' | 'stuck' | 'failed'; project: string; disk: number;
}
interface Booking { id: string; resident: string; user: string; start: number; end: number; mine: boolean; status?: string; note: string | null }
interface Store { revision: number; examples: Example[]; bookings: Booking[]; downloaded: boolean }

let store: Store | null = null;

function data(): Store {
	if (store?.revision === getMockupRevision()) return store;
	const now = Date.now();
	const slot = Math.floor(now / (15 * MINUTE)) * 15 * MINUTE;
	const example = (id: string, over: Partial<Example>): Example => ({
		id: `mock-resident-${id}`, name: `gpu-lab-${id}`, created: now - 72 * HOUR, ip: null, inside: `10.0.0.${40 + Number(id)}`, vpn: false,
		linked: false, state: 'ready', project: 'mock-admin-project', disk: 160, ...over,
	});
	store = {
		revision: getMockupRevision(), downloaded: false,
		examples: [
			example('1', { ip: '203.0.113.21' }),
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

function reservation(booking: Booking, now: number): GpuReservation {
	const example = data().examples.find((entry) => entry.id === booking.resident);
	const status = bookingStatus(booking, now);
	const host = example?.ip ?? example?.inside ?? '';
	return {
		reservation_id: booking.id, mode: 'resident', resident_id: booking.resident, gpu_profile: PROFILE, gpu_count: 1, gpu_indices: null,
		starts_at: new Date(booking.start).toISOString(), ends_at: new Date(booking.end).toISOString(), note: booking.note, booked_by: booking.user,
		status, revision: `mock-${booking.end}`, instance_id: null, instance_request: null, last_error_code: null, running_after_end: false,
		can_manage: booking.mine,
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

	if (method === 'GET' && path === `${BASE}/settings`) {
		return {
			domain_id: 'mock-domain', mode: 'resident', can_manage: manager,
			...(manager ? { management_account: 'afterglow-admin', management_public_key: 'ssh-ed25519 EXAMPLE afterglow-example' } : {}),
			resident_instances: current.examples.map((example) => instance(example, now)),
		} satisfies GpuReservationSettings;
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
			});
		}
		return instance(current.examples.find((example) => example.id === id)!, now);
	}
	const residentId = path.match(/^\/api\/v1\/gpu-reservations\/resident-instances\/([^/]+)$/)?.[1];
	if (method === 'DELETE' && residentId) {
		requireManager();
		current.examples = current.examples.filter((example) => example.id !== decodeURIComponent(residentId));
		return null;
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
	const [, bookingId, action] = path.match(/^\/api\/v1\/gpu-reservations\/([^/]+)(?:\/(cancel|finish))?$/) ?? [];
	const booking = bookingId ? current.bookings.find((row) => row.mine && row.id === decodeURIComponent(bookingId)) : undefined;
	if (bookingId && method === 'GET' && !action) {
		if (!booking) throw new ApiError(404, 'gpu_reservation_not_found');
		const required = current.examples.find((example) => example.id === booking.resident)?.vpn ?? false;
		return { ...reservation(booking, now), vpn_required: required } satisfies OwnGpuReservation;
	}
	if (booking && method === 'POST' && action) {
		booking.status = action === 'cancel' ? 'cancelled' : 'completed';
		booking.end = Math.min(booking.end, now);
		return reservation(booking, now);
	}
	return undefined;
}
