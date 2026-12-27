import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: { get: mocks.get }, getBaseUrl: () => 'http://localhost:8000' }));

import { ApiError } from '$lib/api/errors';
import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
import type { OwnGpuReservation, ResidentStatus } from '$lib/types/gpuReservation';
import { createGpuOperations, observeBooking, observeResident } from '../gpuOperations.svelte';

const STATUS = '/api/v1/gpu-reservations/resident-instances/status';
const STORAGE = 'afterglow_gpu_operations_v1';
const initialAuth = get(auth);
const NOW = Date.parse('2026-12-26T00:00:00Z');

const resident = (id: string, values: Partial<ResidentStatus> = {}): ResidentStatus => ({
	resident_id: id, name: id, gpu_profile: 'H100', gpu_count: 1, status: 'provisioning', ready: false, instance_id: null, last_error_code: null,
	phase: 'creating', created_at: new Date(NOW).toISOString(), changed_at: new Date(NOW).toISOString(),
	check: { checked_at: null, state: 'unknown' }, ssh: 'waiting', fixed_ip: null, access_mode: 'public',
	bookings: { current: [], next: null, count: 0 }, resize: null, volumes: { total: 0, working: 0, failed: 0 },
	vpn: { enabled: false, gateway: null, last_error_code: null }, ...values,
});
const booking = (values: Partial<OwnGpuReservation> = {}): OwnGpuReservation => ({
	reservation_id: 'b1', mode: 'resident', resident_id: 'one', gpu_profile: 'H100', gpu_count: 1, gpu_indices: null,
	starts_at: new Date(NOW - 1000).toISOString(), ends_at: new Date(NOW + 3_600_000).toISOString(), note: null, booked_by: 'me', status: 'active', revision: 'r',
	instance_id: 'srv', instance_request: null, last_error_code: null, running_after_end: false, can_manage: true, vpn_required: false,
	access: { user: 'me', host: '203.0.113.1', internal_ip: null, command: 'ssh me@203.0.113.1' }, ...values,
} as OwnGpuReservation);

function signIn(values: Partial<typeof initialAuth> = {}) {
	auth.set({ ...initialAuth, token: 't', sessionId: 's', userId: 'u', projectId: 'p', domainId: 'd', identityDomainId: 'd', ...values });
	// The session is verified again after every change of the person or the scope.
	authReady.set(true);
}
let rows: ResidentStatus[];
let store: ReturnType<typeof createGpuOperations>;
let unmount: () => void;
const settle = (ms = 0) => vi.advanceTimersByTimeAsync(ms);
const reads = () => mocks.get.mock.calls.length;

beforeEach(() => {
	vi.useFakeTimers({ now: NOW });
	sessionStorage.clear();
	rows = [];
	mocks.get.mockReset().mockImplementation(async (path: string) => {
		if (path === STATUS) return { observed_at: '', residents: rows };
		return booking();
	});
	signIn();
	projectSwitching.set(false);
	logoutInProgress.set(false);
	store = createGpuOperations();
	unmount = store.mount();
});
afterEach(() => {
	unmount();
	vi.useRealTimers();
	authReady.set(false);
	auth.set(initialAuth);
});

describe('GPU reservation operations', () => {
	it('asks nothing without an operation and stops when every operation is finished', async () => {
		await settle(120_000);
		expect(reads()).toBe(0);
		rows = [resident('one')];
		store.track({ id: 'one', kind: 'create', name: 'one', residentId: 'one' });
		await settle(1);
		expect(store.list[0]).toMatchObject({ step: 'creating', state: 'running', finishedAt: null });
		rows = [resident('one', { status: 'ready', phase: 'ready', ready: true, instance_id: 'srv' })];
		await settle(5000);
		expect(store.list[0]).toMatchObject({ step: 'ready', state: 'done', instanceId: 'srv' });
		const before = reads();
		await settle(300_000);
		expect(reads()).toBe(before);
	});

	it('follows several creations with one request and keeps them apart', async () => {
		rows = [resident('one'), resident('two', { status: 'error', phase: 'booting', instance_id: 'srv', last_error_code: 'gpu_resident_instance_build_failed' })];
		store.track({ id: 'one', kind: 'create', name: 'one' });
		store.track({ id: 'two', kind: 'create', name: 'two' });
		await settle(1);
		expect(reads()).toBe(1);
		expect(store.find('one')?.state).toBe('running');
		expect(store.find('two')).toMatchObject({ state: 'failed', code: 'gpu_resident_instance_build_failed' });
		store.dismiss('two');
		expect(store.list.map((entry) => entry.id)).toEqual(['one']);
	});

	it('says that the state could not be read and recovers', async () => {
		rows = [resident('one')];
		store.track({ id: 'one', kind: 'create', name: 'one' });
		await settle(1);
		mocks.get.mockRejectedValueOnce(new Error('offline'));
		await settle(5000);
		expect(store.list[0]).toMatchObject({ readable: false, state: 'running', step: 'creating' });
		await settle(60_000);
		expect(store.list[0].readable).toBe(true);
	});

	it('comes back after a reload and continues from the server state', async () => {
		rows = [resident('one')];
		store.track({ id: 'one', kind: 'create', name: 'one' });
		await settle(1);
		unmount();
		store = createGpuOperations();
		unmount = store.mount();
		expect(store.list[0]).toMatchObject({ id: 'one', step: 'creating' });
		rows = [resident('one', { status: 'starting', phase: 'booting', instance_id: 'srv' })];
		await settle(5000);
		expect(store.list[0].step).toBe('booting');
	});

	it('ignores broken saved entries', () => {
		unmount();
		sessionStorage.setItem(STORAGE, JSON.stringify([null, { id: 1 }, { id: 'x', kind: 'other' }]));
		store = createGpuOperations();
		unmount = store.mount();
		expect(store.list).toEqual([]);
	});

	it('never shows or asks for another account, project or signed-out session', async () => {
		rows = [resident('one')];
		store.track({ id: 'one', kind: 'create', name: 'one' });
		await settle(1);
		for (const other of [{ userId: 'other', sessionId: 's2' }, { projectId: 'p2' }, { domainId: 'd2' }]) {
			signIn(other);
			const before = reads();
			await settle(60_000);
			expect(store.list, JSON.stringify(other)).toEqual([]);
			expect(reads(), JSON.stringify(other)).toBe(before);
		}
		signIn();
		await settle(5000);
		expect(store.list).toHaveLength(1);
		auth.set({ ...initialAuth, token: null });
		expect(store.list).toEqual([]);
		expect(sessionStorage.getItem(STORAGE) ?? '[]').toBe('[]');
		const before = reads();
		await settle(60_000);
		expect(reads()).toBe(before);
	});

	it('drops an answer that belongs to the project that was left', async () => {
		const answer = Promise.withResolvers<unknown>();
		mocks.get.mockImplementationOnce(() => answer.promise);
		store.track({ id: 'one', kind: 'create', name: 'one' });
		await settle(1);
		signIn({ projectId: 'p2' });
		answer.resolve({ observed_at: '', residents: [] });
		await settle(1);
		signIn();
		expect(store.find('one')?.state).toBe('running');
	});

	it('finishes a booking that starts later instead of waiting for hours', async () => {
		const startsAt = new Date(NOW + 3 * 3_600_000).toISOString();
		mocks.get.mockResolvedValue(booking({ status: 'scheduled', starts_at: startsAt, access: null }));
		store.track({ id: 'b1', kind: 'booking', name: 'Lab', startsAt });
		await settle(1);
		expect(store.list[0]).toMatchObject({ state: 'scheduled', step: 'waiting', startsAt, finishedAt: expect.any(Number) });
		const before = reads();
		await settle(2 * 3_600_000);
		expect(reads()).toBe(before);
	});

	it('watches a booking made ahead again when its start comes, so the card reaches the SSH command', async () => {
		const startsAt = new Date(NOW + 3 * 3_600_000).toISOString();
		mocks.get.mockResolvedValue(booking({ status: 'scheduled', starts_at: startsAt, access: null }));
		store.track({ id: 'b1', kind: 'booking', name: 'Lab', startsAt });
		await settle(1);
		mocks.get.mockResolvedValue(booking({ starts_at: startsAt }));
		await settle(3 * 3_600_000);
		expect(store.list[0]).toMatchObject({ state: 'done', step: 'ready', command: 'ssh me@203.0.113.1' });
	});

	it('reports a booking of someone else or a deleted one as gone', async () => {
		mocks.get.mockRejectedValue(new ApiError(404, 'gpu_reservation_not_found'));
		store.track({ id: 'b1', kind: 'booking', name: 'Lab' });
		await settle(1);
		expect(store.list[0].state).toBe('gone');
	});
});

describe('what the server state means for the card', () => {
	it('reads a booking', () => {
		expect(observeBooking(booking(), NOW)).toMatchObject({ state: 'done', step: 'ready', command: 'ssh me@203.0.113.1' });
		expect(observeBooking(booking({ status: 'scheduled', starts_at: new Date(NOW + 60_000).toISOString(), access: null }), NOW)).toMatchObject({ state: 'running', step: 'waiting' });
		expect(observeBooking(booking({ status: 'waiting_capacity', access: null, last_error_code: 'gpu_resident_not_ready' }), NOW)).toMatchObject({ state: 'attention', step: 'preparing', code: 'gpu_resident_not_ready' });
		expect(observeBooking(booking({ status: 'failed' }), NOW).state).toBe('failed');
		expect(observeBooking(booking({ status: 'cancelled' }), NOW).state).toBe('gone');
	});

	it('asks for attention when management SSH cannot connect, and not before the boot had time', () => {
		const stuck = resident('one', { status: 'starting', phase: 'ssh', ssh: 'failed', instance_id: 'srv', last_error_code: 'gpu_resident_management_ssh_unavailable' });
		expect(observeResident(stuck, NOW + 60_000).state).toBe('running');
		expect(observeResident(stuck, NOW + 6 * 60_000)).toMatchObject({ state: 'attention', step: 'connecting' });
		expect(observeResident(undefined, NOW).state).toBe('gone');
	});
});
