// @vitest-environment node
import { describe, expect, it } from 'vitest';
import type { GpuResponse } from '$lib/types/gpu';
import type { HostHealthSnapshot, MonitoredHost } from '$lib/types/hostHealth';
import { allocated, gpuFor, hostOverall, joinHosts, type HostSources, type HypervisorRow } from '../hostInventory';

function nova(id: string, name: string, over: Partial<HypervisorRow> = {}): HypervisorRow {
	return {
		id, name, service_host: name, host_ip: null, state: 'up', status: 'enabled', vcpus: 16, vcpus_used: 4, vcpus_allowed: 64,
		memory_size_mb: 32768, memory_used_mb: 8192, memory_allowed_mb: 32768, local_disk_gb: 100, local_disk_used_gb: 20, running_vms: 2, ...over,
	};
}
function measured(name: string, role: MonitoredHost['role'] = 'compute', address: string | null = null, cpu: number | null = 25): MonitoredHost {
	const metric = (value: number | null, unit: '%' | 'B/s' = '%') => ({ value, unit, series: [] });
	return {
		id: `${role}:${name}`, name, role, address,
		reachability: { status: 'up', checked_at: null, latency_ms: 1, error: null },
		heartbeat: { status: 'up', updated_at: null, source: 'nova-compute' },
		metrics: { cpu: metric(cpu), memory: metric(cpu), disk: metric(cpu), network_rx: metric(cpu, 'B/s'), network_tx: metric(cpu, 'B/s') },
		metrics_error: null, interfaces: null, interfaces_omitted: null,
	} satisfies HostHealthSnapshot['hosts'][number];
}
const sources = (over: Partial<HostSources> = {}): HostSources => ({
	allocation: 'current', allocationKnown: true, gpu: { data: null, failed: false, state: 'loading' }, sensors: { data: null, state: 'loading' }, observation: 'current', verified: true, ...over,
});

describe('joining Nova hypervisors with observed hosts', () => {
	it('joins a full hypervisor name to its short service host, ignoring letter case', () => {
		const rows = joinHosts([nova('1', 'gpu-1.site.example', { service_host: 'GPU-1', host_ip: '10.0.0.1' })], [measured('gpu-1', 'compute', '10.0.0.1')]);
		expect(rows).toHaveLength(1);
		expect(rows[0]).toMatchObject({ name: 'gpu-1.site.example', gap: null, allocation: { id: '1' }, observation: { name: 'gpu-1' } });
	});

	it('never guesses that a short name and a full name are the same host', () => {
		const rows = joinHosts([nova('1', 'compute-1.site-a')], [measured('compute-1', 'compute', '10.9.9.9')]);
		expect(rows.map((row) => [row.name, row.gap])).toEqual([['compute-1', 'notAllocated'], ['compute-1.site-a', 'notObserved']]);
	});

	it('joins a renamed configured target by its node address, but not by an address two hypervisors share', () => {
		expect(joinHosts([nova('1', 'compute-1', { host_ip: '10.0.0.1' })], [measured('rack-7', 'compute', '10.0.0.1')])).toHaveLength(1);
		const shared = joinHosts([nova('1', 'a', { host_ip: '10.0.0.1' }), nova('2', 'b', { host_ip: '10.0.0.1' })], [measured('rack-7', 'compute', '10.0.0.1')]);
		expect(shared).toHaveLength(3);
		expect(shared.every((row) => !row.allocation || !row.observation)).toBe(true);
	});

	it('assigns the measurement to nobody when several hypervisors share one service host', () => {
		const rows = joinHosts([nova('1', 'bm-1', { service_host: 'ironic' }), nova('2', 'bm-2', { service_host: 'ironic' })], [measured('ironic')]);
		expect(rows).toHaveLength(3);
		expect(rows.every((row) => row.gap === 'sharedServiceHost')).toBe(true);
		expect(new Set(rows.map((row) => row.key)).size).toBe(3);
	});

	it('keeps one row for a node observed as compute and controller, measured by the observation that has values', () => {
		const rows = joinHosts([nova('1', 'node-1')], [measured('node-1', 'controller'), measured('node-1', 'compute', null, null)]);
		expect(rows).toHaveLength(1);
		expect(rows[0].roles).toEqual(['compute', 'controller']);
		expect(rows[0].observation?.role).toBe('controller');
	});

	it('keeps control and storage nodes without calling the missing allocation a problem', () => {
		const rows = joinHosts([nova('1', 'compute-1')], [measured('store-1', 'storage'), measured('ctl-1', 'controller'), measured('compute-1')]);
		expect(rows.map((row) => [row.name, row.gap])).toEqual([['compute-1', null], ['ctl-1', null], ['store-1', null]]);
	});

	it('gives a host the same key and order whichever source arrives first', () => {
		const hypervisors = [nova('2', 'compute-10.example', { service_host: 'compute-10' }), nova('1', 'compute-2')];
		const observed = [measured('compute-10'), measured('compute-2')];
		const keys = (rows: ReturnType<typeof joinHosts>) => rows.map((row) => row.key);
		const both = keys(joinHosts(hypervisors, observed));
		expect(both).toEqual(['compute-2', 'compute-10']);
		expect(keys(joinHosts(hypervisors, []))).toEqual(both);
		expect(keys(joinHosts([], observed))).toEqual(both);
	});

	it('claims a gap only after both sources answered', () => {
		expect(joinHosts([nova('1', 'compute-1')], [], { allocation: true, observation: false })[0].gap).toBeNull();
		expect(joinHosts([], [measured('compute-1')], { allocation: false, observation: true })[0].gap).toBeNull();
	});
});

describe('host status and allocated values', () => {
	const [joined] = joinHosts([nova('1', 'compute-1')], [measured('compute-1')]);

	it('reports healthy only when both sources are current and agree', () => {
		expect(hostOverall(joined, sources())).toBe('ok');
		expect(hostOverall(joined, sources({ observation: 'stale', verified: false }))).toBe('unknown');
		expect(hostOverall(joined, sources({ allocation: 'failed' }))).toBe('unknown');
		expect(hostOverall(joined, sources({ allocation: 'loading' }))).not.toBe('ok');
		expect(hostOverall(joinHosts([nova('1', 'compute-1')], [])[0], sources())).toBe('unknown');
	});

	it('puts a current failure above blocked scheduling, and blocked scheduling above healthy', () => {
		const at = (over: Partial<HypervisorRow>) => hostOverall(joinHosts([nova('1', 'compute-1', over)], [measured('compute-1')])[0], sources());
		expect(at({ state: 'down', status: 'disabled' })).toBe('down');
		expect(at({ status: 'disabled' })).toBe('blocked');
	});

	it('does not call a storage node unverified for the Nova heartbeat it never sends', () => {
		const storage = measured('store-1', 'storage');
		storage.heartbeat = { status: 'unknown', updated_at: null, source: null };
		expect(hostOverall(joinHosts([], [storage])[0], sources())).toBe('ok');
		const compute = measured('compute-1');
		compute.heartbeat = { status: 'unknown', updated_at: null, source: null };
		expect(hostOverall(joinHosts([nova('1', 'compute-1')], [compute])[0], sources())).toBe('unknown');
	});

	it('separates zero used from an unreported total', () => {
		expect(allocated(0, 64, 16)).toEqual({ used: 0, total: 64 });
		expect(allocated(0, 0, 16)).toEqual({ used: 0, total: 16 });
		expect(allocated(0, 0, 0)).toBeNull();
		expect(allocated(null, 64, 16)).toBeNull();
	});

	it('says "no GPU" only from a complete Placement answer', () => {
		const row = nova('1', 'compute-1');
		const data = (over: Partial<GpuResponse> = {}): GpuResponse => ({ hosts: [], aggregated_hosts: [], gpu_types: [], summary: { total_hosts: 0, total_gpus: 0, used_gpus: 0, available_gpus: 0 }, ...over });
		expect(gpuFor(row, { data: null, failed: false }).state).toBe('loading');
		expect(gpuFor(row, { data: null, failed: true }).state).toBe('failed');
		expect(gpuFor(row, { data: data({ unread_hosts: ['compute-1'] }), failed: false }).state).toBe('unread');
		expect(gpuFor(row, { data: data(), failed: false }).state).toBe('none');
	});
});
