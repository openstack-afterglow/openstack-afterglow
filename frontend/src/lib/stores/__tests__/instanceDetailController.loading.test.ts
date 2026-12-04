import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import type { Instance } from '$lib/types/compute';
import type { InstanceDetailController } from '../instanceDetailController.svelte';

const { ApiError, mockGet, mocks, replay } = vi.hoisted(() => ({
	mockGet: vi.fn(),
	mocks: { autoRefreshActive: false },
	replay: { load: vi.fn(), begin: vi.fn(), state: vi.fn(), applied: vi.fn(), discarded: vi.fn(), record: vi.fn() },
	ApiError: class extends Error {
		constructor(public status: number, message: string, public code?: string) { super(message); }
	},
}));

vi.mock('$lib/api/client', () => ({
	api: { get: mockGet, post: vi.fn(), put: vi.fn(), delete: vi.fn(), withExperience() { return this; } },
	ApiError,
}));
vi.mock('$lib/utils/experience', () => ({
	beginExperienceLoad: replay.load, beginExperienceAction: replay.begin, experienceState: replay.state,
	experienceApplied: replay.applied, experienceDiscarded: replay.discarded, recordExperience: replay.record,
}));
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'token', projectId: 'project' }),
	canWrite: writable(false),
}));
vi.mock('$lib/utils/autoRefresh.svelte', () => ({
	createAutoRefresh: (_refresh: unknown, options: { storageKey: string }) => ({
		active: mocks.autoRefreshActive && options.storageKey === 'instance-detail',
		intervalSeconds: 30,
		intervalOptions: [15, 30, 60, 120],
	}),
}));

import Probe from './_InstanceDetailControllerProbe.svelte';


const instance = (id: string, name: string): Instance => ({
	id,
	name,
	status: 'ACTIVE',
	image_name: 'Ubuntu',
	flavor_name: 'small',
	ip_addresses: [],
	created_at: null,
	union_libraries: [],
	union_strategy: null,
});

function resolvedAncillary(path: string): unknown {
	if (path.endsWith('/security-groups')) return { ports: [], security_groups: [] };
	if (path.endsWith('/owner')) return { display: '' };
	return [];
}

describe('instance detail loading graph', () => {
	beforeEach(() => {
		vi.clearAllMocks();
		mocks.autoRefreshActive = false;
		replay.load.mockReturnValue({ action: 'load' });
		replay.applied.mockResolvedValue(undefined);
		mockGet.mockReset();
	});

	it('starts all core and ancillary GETs together and releases ancillary data independently', async () => {
		const primary = Promise.withResolvers<Instance>();
		const networks = Promise.withResolvers<Array<{ id: string; name: string }>>();
		mockGet.mockImplementation((path: string) => {
			if (path === '/api/v1/instances/instance-1') return primary.promise;
			if (path === '/api/v1/networks') return networks.promise;
			return Promise.resolve(resolvedAncillary(path));
		});
		let controller: InstanceDetailController | null = null;
		render(Probe, {
			source: { id: 'instance-1', projectId: 'project' },
			onReady: (value) => { controller = value; },
		});
		await vi.waitFor(() => expect(controller).not.toBeNull());

		const request = controller!.fetchInstance('instance-1');
		networks.resolve([{ id: 'network-1', name: 'private' }]);
		await vi.waitFor(() => expect(screen.getByTestId('detail-network-count').textContent).toBe('1'));
		expect(screen.getByTestId('detail-loading').textContent).toBe('loading');

		primary.resolve(instance('instance-1', 'primary-instance'));
		await request;
		expect(screen.getByTestId('detail-instance').textContent).toBe('primary-instance');
		expect(screen.getByTestId('detail-loading').textContent).toBe('ready');
	});

	it('waits for every derivation input without delaying primary detail', async () => {
		const floatingIps = Promise.withResolvers<Array<{ floating_ip_address: string }>>();
		const attachments = Promise.withResolvers<Array<{ volume_id: string }>>();
		const allVolumes = Promise.withResolvers<Array<{ id: string; status: string }>>();
		mockGet.mockImplementation((path: string) => {
			if (path === '/api/v1/instances/instance-1') {
				return Promise.resolve({
					...instance('instance-1', 'primary-instance'),
					ip_addresses: [{ addr: '203.0.113.10', type: 'floating' }],
				});
			}
			if (path === '/api/v1/networks/floating-ips') return floatingIps.promise;
			if (path === '/api/v1/instances/instance-1/volumes') return attachments.promise;
			if (path === '/api/v1/volumes') return allVolumes.promise;
			return Promise.resolve(resolvedAncillary(path));
		});
		let controller: InstanceDetailController | null = null;
		render(Probe, {
			source: { id: 'instance-1', projectId: 'project' },
			onReady: (value) => { controller = value; },
		});
		await vi.waitFor(() => expect(controller).not.toBeNull());

		await controller!.fetchInstance('instance-1');
		expect(screen.getByTestId('detail-instance').textContent).toBe('primary-instance');
		expect(screen.getByTestId('detail-floating-count').textContent).toBe('0');
		expect(screen.getByTestId('detail-volume-count').textContent).toBe('0');

		floatingIps.resolve([{ floating_ip_address: '203.0.113.10' }]);
		await vi.waitFor(() => expect(screen.getByTestId('detail-floating-count').textContent).toBe('1'));

		allVolumes.resolve([
			{ id: 'volume-attached', status: 'available' },
			{ id: 'volume-free', status: 'available' },
		]);
		await Promise.resolve();
		expect(screen.getByTestId('detail-volume-count').textContent).toBe('0');
		attachments.resolve([{ volume_id: 'volume-attached' }]);
		await vi.waitFor(() => expect(screen.getByTestId('detail-volume-count').textContent).toBe('1'));
	});

	it('ignores a previous instance response after a newer generation starts', async () => {
		const oldPrimary = Promise.withResolvers<Instance>();
		const newPrimary = Promise.withResolvers<Instance>();
		mockGet.mockImplementation((path: string) => {
			if (path === '/api/v1/instances/old-id') return oldPrimary.promise;
			if (path === '/api/v1/instances/new-id') return newPrimary.promise;
			return Promise.resolve(resolvedAncillary(path));
		});
		const source = { id: 'old-id', projectId: 'project' };
		let controller: InstanceDetailController | null = null;
		render(Probe, { source, onReady: (value) => { controller = value; } });
		await vi.waitFor(() => expect(controller).not.toBeNull());

		void controller!.fetchInstance('old-id');
		source.id = 'new-id';
		const latest = controller!.fetchInstance('new-id');
		newPrimary.resolve(instance('new-id', 'new-instance'));
		await latest;
		expect(screen.getByTestId('detail-instance').textContent).toBe('new-instance');

		oldPrimary.resolve(instance('old-id', 'old-instance'));
		await Promise.resolve();
		expect(screen.getByTestId('detail-instance').textContent).toBe('new-instance');
	});
	it('emits one primary-owner applied observation per detail poll without multiplying fanout tails', async () => {
		const networks = Promise.withResolvers<unknown[]>();
		mockGet.mockImplementation((path: string) => path === '/api/v1/instances/instance-1'
			? Promise.resolve(instance('instance-1', 'private-native-canary'))
			: path === '/api/v1/networks' ? networks.promise : Promise.resolve(resolvedAncillary(path)));
		let controller: InstanceDetailController | null = null;
		render(Probe, { source: { id: 'instance-1', projectId: 'project' }, onReady: value => { controller = value; } });
		await vi.waitFor(() => expect(controller).not.toBeNull());
		await controller!.fetchInstance('instance-1', { silent: true });
		expect(screen.getByTestId('detail-instance').textContent).toBe('private-native-canary');
		expect(replay.applied).toHaveBeenCalledTimes(1);
		networks.resolve([]);
		await vi.waitFor(() => expect(replay.applied).toHaveBeenCalledTimes(1));
		await controller!.fetchInstance('instance-1', { silent: true });
		await vi.waitFor(() => expect(replay.applied).toHaveBeenCalledTimes(2));
		// Two detail reads of nine GETs each: instance, floating IPs, interfaces, volumes, storage attachments,
		// security groups, available volumes, networks and owner.
		expect(mockGet).toHaveBeenCalledTimes(18);
		expect(JSON.stringify([...replay.state.mock.calls, ...replay.applied.mock.calls])).not.toContain('canary');
	});

	it('polls only status, then reconciles full detail once after the VM settles', async () => {
		mocks.autoRefreshActive = true;
		const path = '/api/v1/instances/instance-1';
		const initial = { ...instance('instance-1', 'original name'), project_id: 'project', task_state: 'reboot_started' };
		const settled = { ...initial, name: 'reconciled name', task_state: null };
		mockGet.mockImplementation((url: string) => {
			if (url === path) return Promise.resolve(initial);
			if (url === `${path}/status`) return Promise.resolve({ id: initial.id, project_id: 'project', status: 'ACTIVE', task_state: 'rebooting' });
			return Promise.resolve(resolvedAncillary(url));
		});
		let controller: InstanceDetailController | null = null;
		vi.useFakeTimers();
		const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
		const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true);
		const view = render(Probe, { source: { id: initial.id, projectId: 'project' }, onReady: value => { controller = value; } });
		try {
			await vi.advanceTimersByTimeAsync(0);
			await controller!.fetchInstance(initial.id);
			await vi.advanceTimersByTimeAsync(0);
			mockGet.mockClear();

			await vi.advanceTimersByTimeAsync(4_000);
			expect(mockGet).toHaveBeenCalledExactlyOnceWith(`${path}/status`, 'token', 'project', { cache: 'no-store', signal: expect.any(AbortSignal) });
			expect(controller!.instance).toMatchObject({ name: initial.name, task_state: 'rebooting' });

			mockGet.mockClear().mockImplementation((url: string) => {
				if (url === path) return Promise.resolve(settled);
				if (url === `${path}/status`) return Promise.resolve({ id: initial.id, project_id: 'project', status: 'ACTIVE', task_state: null });
				return Promise.resolve(resolvedAncillary(url));
			});
			await vi.advanceTimersByTimeAsync(4_000);
			expect(mockGet).toHaveBeenCalledTimes(10);
			expect(mockGet).toHaveBeenCalledWith(path, 'token', 'project', { refresh: true });
			expect(controller!.instance).toMatchObject(settled);
			await vi.advanceTimersByTimeAsync(4_000);
			expect(mockGet).toHaveBeenCalledTimes(10);
		} finally {
			view.unmount();
			hidden.mockRestore();
			online.mockRestore();
			vi.useRealTimers();
		}
	});

	it('discards an overlapping status result and closes only for a confirmed missing instance', async () => {
		mocks.autoRefreshActive = true;
		const path = '/api/v1/instances/instance-1';
		const initial = { ...instance('instance-1', 'current'), project_id: 'project', status: 'DELETING' };
		const stale = Promise.withResolvers<never>();
		const onDelete = vi.fn();
		let statusRead = 0;
		mockGet.mockImplementation((url: string) => {
			if (url === path) return Promise.resolve(initial);
			if (url !== `${path}/status`) return Promise.resolve(resolvedAncillary(url));
			switch (++statusRead) {
				case 1: return stale.promise;
				case 2: return Promise.reject(new ApiError(503, 'Temporarily unavailable'));
				case 3: return Promise.reject(new ApiError(404, 'Not Found'));
				case 4: return Promise.resolve(null);
				default: return Promise.reject(new ApiError(404, 'Instance missing', 'instance_not_found'));
			}
		});
		let controller: InstanceDetailController | null = null;
		vi.useFakeTimers();
		const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
		const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true);
		const view = render(Probe, { source: { id: initial.id, projectId: 'project' }, onReady: value => { controller = value; }, onDelete });
		try {
			await vi.advanceTimersByTimeAsync(0);
			await controller!.fetchInstance(initial.id);
			await vi.advanceTimersByTimeAsync(4_000);
			const signal: AbortSignal | undefined = mockGet.mock.calls.find(([url]) => url === `${path}/status`)?.[3]?.signal;
			await controller!.fetchInstance(initial.id, { silent: true });
			await vi.advanceTimersByTimeAsync(0);
			expect(signal?.aborted).toBe(true);
			stale.reject(new ApiError(404, 'Instance missing', 'instance_not_found'));
			await vi.advanceTimersByTimeAsync(12_000);
			expect(statusRead).toBe(4);
			expect(onDelete).not.toHaveBeenCalled();
			expect(controller!.instance).toMatchObject(initial);
			await vi.advanceTimersByTimeAsync(4_000);
			expect(onDelete).toHaveBeenCalledOnce();
			expect(controller!.instance).toBeNull();
		} finally {
			view.unmount();
			hidden.mockRestore();
			online.mockRestore();
			vi.useRealTimers();
		}
	});
});
