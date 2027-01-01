import { describe, expect, it } from 'vitest';
import type { GpuResponse } from '$lib/types/gpu';
import type { HostHealthSnapshot } from '$lib/types/hostHealth';
import { isMockupPathAllowed } from './contracts';
import { mockAdminHosts } from './adminHosts';
import { getMockupState } from './state';

const read = <T>(path: string) => mockAdminHosts('GET', path, 'admin') as T;

describe('tutorial hypervisor page data', () => {
	it('opens the page and answers every read of it for the administrator profile only', () => {
		expect(isMockupPathAllowed('admin', '/admin/hypervisors')).toBe(true);
		for (const path of ['hypervisors', 'gpu-hosts', 'host-health', 'host-providers']) {
			expect(read(`/api/v1/admin/${path}`)).toBeDefined();
			expect(mockAdminHosts('GET', `/api/v1/admin/${path}`, 'on')).toBeUndefined();
		}
		expect(mockAdminHosts('POST', '/api/v1/admin/hypervisors/mock-hypervisor-a/remove', 'admin')).toBeUndefined();
	});

	it('describes the same hosts in every source', () => {
		const hosts = read<{ id: string; name: string; service_host: string }[]>('/api/v1/admin/hypervisors');
		const snapshot = read<HostHealthSnapshot>('/api/v1/admin/host-health');
		expect(snapshot.hosts.filter((host) => host.role === 'compute').map((host) => host.name)).toEqual(hosts.map((host) => host.service_host));
		expect(new Set(snapshot.hosts.map((host) => host.role)).size).toBe(3);
		expect(Date.now() - Date.parse(snapshot.collected_at!)).toBeLessThan(5_000);
		for (const host of read<GpuResponse>('/api/v1/admin/gpu-hosts').aggregated_hosts) expect(hosts.map((item) => item.name)).toContain(host.name);
		const placed = new Set(getMockupState().admin.instances.map((server) => server.host));
		for (const host of hosts) expect(read<{ servers: unknown[] }>(`/api/v1/admin/hypervisors/${host.id}`).servers.length > 0).toBe(placed.has(host.name));
	});
});
