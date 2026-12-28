import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { derived, writable } from 'svelte/store';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('$lib/api/client', () => ({
	api: { get: mocks.get, post: vi.fn(async () => ({})), put: vi.fn(), patch: vi.fn(), delete: vi.fn(), withExperience() { return this; } },
	ApiError: class extends Error { status = 500; },
	getBaseUrl: () => 'http://localhost:8000',
}));
vi.mock('$app/state', () => ({ page: { url: new URL('http://localhost/dashboard/compute/gpu-reservations'), state: {}, params: {}, data: {} } }));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), pushState: vi.fn(), replaceState: vi.fn() }));
vi.mock('$lib/api/mutations', () => ({ apiMut: (_label: string, dispatch: () => Promise<unknown>) => dispatch() }));
vi.mock('$lib/stores/auth', () => {
	const auth = writable({ token: 'token-a', projectId: 'project-a', userId: 'user-a', username: 'pieroot', canWrite: true });
	return { auth, authReady: writable(true), projectSwitching: writable(false), logoutInProgress: writable(false), isMockAuthActive: () => false, canWrite: derived(auth, ($auth) => $auth.canWrite) };
});

import { t } from '$lib/i18n/ns/instance';
import { t as tr } from '$lib/i18n/ns/gpu-reservation';
import { t as tc } from '$lib/i18n/ns/common';
import { page } from '$app/state';
import { goto } from '$app/navigation';
import { api } from '$lib/api/client';
import { systemSize } from '$lib/utils/highPerformance';
import Page from '../+page.svelte';

const eligibility = { selectable: true, blockers: [], requirements: { instances: 1, cores: 16, ram_mb: 65536, gpus: {} }, remaining: { instances: 9, cores: 99, ram_mb: 999999, gpus: {} } };
const flavors = [
	{ id: 'small', name: 'cpu.small', vcpus: 4, ram: 8192, disk: 20, is_public: true, extra_specs: {}, eligibility, high_performance: false },
	// Large by any measure, but the server does not call it high-performance, so it is not offered.
	{ id: 'other', name: 'cpu.other', vcpus: 64, ram: 262144, disk: 20, is_public: true, extra_specs: {}, eligibility, high_performance: false },
	{ id: 'system-a', name: 'cpu.a', vcpus: 12, ram: 40960, disk: 20, is_public: true, extra_specs: {}, eligibility, high_performance: true },
	{ id: 'system-b', name: 'cpu.b', vcpus: 16, ram: 65536, disk: 20, is_public: true, extra_specs: {}, eligibility, high_performance: true },
];
const resident = { resident_id: 'lane-a', name: 'big-memory', gpu_profile: '16 vCPU / 64 GiB', gpu_count: 0, compute: { vcpus: 16, ram_mb: 65536 }, status: 'ready', ready: true };
const metric = (value: number) => ({ unit: '%', status: 'available', series: [{ ts: Math.floor(Date.now() / 1000) - 30, value }] });

function serve(mode: 'on_demand' | 'resident', serverTime?: string) {
	mocks.get.mockImplementation(async (path: string) => {
		if (path === '/api/v1/gpu-reservations/server-time') return { server_time: serverTime, timezone: 'UTC' };
		if (path === '/api/v1/gpu-reservations/booking-quota') return { used: 0, limit: 4, next_release_at: null, next_available_at: null };
		if (path === '/api/v1/gpu-reservations/settings/booking-quota') return { default_limit: null, system_default: 4, users: [] };
		if (path === '/api/v1/gpu-reservations/settings') return { mode, can_manage: false, resident_instances: mode === 'resident' ? [resident] : [] };
		if (path === '/api/v1/gpu-reservations/high-performance') return { min_vcpus: 12, over_ram_gib: 32, enforced: true, max_hours: 48, mode, can_manage: false };
		if (path === '/api/v1/gpu-reservations/capacity') return { state: 'active', policy_ready: true, profiles: [], compute: {
			vcpus: { domain_limit: 64, domain_in_use: 10, domain_available: 54 }, ram_mb: { domain_limit: -1, domain_in_use: 20480, domain_available: -1 },
		} };
		if (path.startsWith('/api/v1/gpu-reservations/resident-metrics/history')) {
			const params = new URL(path, 'http://localhost').searchParams;
			const step = Number(params.get('step'));
			const start = Math.floor(Date.parse(params.get('from')!) / 1000 / step) * step;
			return { start, step_s: step, count: 1, lanes: [{ ...resident, gpu_models: {}, gpu_metrics: {}, metrics: {
				cpu: { unit: '%', status: 'available', values: [37] }, memory: { unit: '%', status: 'available', values: [52] },
			} }] };
		}
		if (path.startsWith('/api/v1/gpu-reservations/resident-metrics')) return { step_s: 60, lanes: [{ ...resident, metrics: { cpu: metric(37), memory: metric(52) }, gpu_metrics: {} }] };
		if (path.startsWith('/api/v1/gpu-reservations/keys')) return { keys: [] };
		if (path.startsWith('/api/v1/gpu-reservations')) return { items: [], next_cursor: null };
		if (path === '/api/v1/flavors') return flavors;
		if (path === '/api/v1/images') return [{ id: 'image-1', name: 'Ubuntu', status: 'active' }, { id: 'image-2', name: 'Rocky', status: 'active' }];
		if (path === '/api/v1/keypairs') return [{ name: 'my-key' }];
		return [];
	});
}
const from = (query: string) => { page.url = new URL(`http://localhost/dashboard/compute/gpu-reservations${query}`) as typeof page.url; };

describe('reservation of systems without a GPU', () => {
	afterEach(() => { cleanup(); mocks.get.mockReset(); vi.mocked(goto).mockClear(); from(''); });

	it('shows the uncached API time at the top of the reservation page and warns if the device clock differs', async () => {
		const serverTime = new Date(Date.now() - 30_000).toISOString();
		serve('resident', serverTime);
		render(Page);
		const clock = await screen.findByTestId('server-clock');
		await waitFor(() => expect(clock.querySelector('time')).toBeTruthy());
		const reading = clock.querySelector('time')!;
		expect(reading.textContent).toMatch(/^\d{2}:\d{2}:\d{2}$/);
		expect(clock.textContent).toContain(tr('serverClock.label'));
		expect(Math.abs(Date.parse(reading.dateTime) - Date.parse(serverTime))).toBeLessThan(2_000);
		expect(await screen.findByText(tr('serverClock.skew'))).toBeTruthy();
		expect(mocks.get).toHaveBeenCalledWith('/api/v1/gpu-reservations/server-time', expect.any(String), 'project-a', expect.objectContaining({ cache: 'no-store' }));
	});

	it('fills the form with the size that the ordinary wizard carried over, and books it', async () => {
		serve('on_demand');
		from('?flavor=system-b&image=image-2&name=solver');
		render(Page);
		expect(await screen.findByText(tr('hpc.chosen', { size: systemSize(16, 65536) }))).toBeTruthy();
		const size = screen.getByLabelText<HTMLSelectElement>(new RegExp(t('gpuReservation.profile')));
		expect([...size.options].map((option) => option.value)).toEqual(['', 'system-a', 'system-b']);
		expect(size.value).toBe('system-b');
		expect(screen.getByLabelText<HTMLInputElement>(new RegExp(t('gpuReservation.name'))).value).toBe('solver');
		// The address no longer carries the choice, so a reload starts fresh.
		await waitFor(() => expect(goto).toHaveBeenCalled());
		expect(String(vi.mocked(goto).mock.calls[0][0])).not.toContain('flavor=');
		await fireEvent.click(screen.getByRole('button', { name: t('gpuReservation.reserve') }));
		await waitFor(() => expect(api.post).toHaveBeenCalled());
		expect(vi.mocked(api.post).mock.calls[0][1]).toMatchObject({ instance: { flavor_id: 'system-b', image_id: 'image-2', name: 'solver', key_name: 'my-key' } });
	});

	it('says so when the carried size can no longer be booked', async () => {
		serve('on_demand');
		from('?flavor=small');
		render(Page);
		expect(await screen.findByText(tr('hpc.chosenGone'))).toBeTruthy();
	});

	it('shows shared CPU and memory, and the rule with the numbers of the server', async () => {
		serve('on_demand');
		render(Page);
		// Only one notice is open at a time; the rule waits behind the introduction.
		await fireEvent.click(await screen.findByRole('button', { name: tc('notices.more', { count: 1 }) }));
		expect(screen.getByText(tr('hpc.rule', { vcpus: 12, ram: 32, hours: 48 }))).toBeTruthy();
		expect(screen.getByText(t('gpuReservation.domainUsage', { used: '10', limit: '64', available: '54' }))).toBeTruthy();
		expect(screen.getByText(t('gpuReservation.domainUsage', { used: '20', limit: '∞', available: '∞' }))).toBeTruthy();
	});

	it('explains booking by the hour in a domain with resident instances, and draws CPU instead of GPU lanes', async () => {
		serve('resident');
		from('?flavor=system-b');
		render(Page);
		expect(await screen.findByText(tr('hpc.chosenResident', { size: systemSize(16, 65536) }))).toBeTruthy();
		expect(await screen.findByText('16 vCPU')).toBeTruthy();
		expect(screen.getByText('64 GiB')).toBeTruthy();
		await waitFor(() => expect(screen.getAllByText(/37/).length).toBeGreaterThan(0));
		expect(screen.queryByText('GPU')).toBeNull();
	});
});
