import { ApiError } from '$lib/api/errors';
import type { AggregatedHost, GpuDevice, GpuResponse } from '$lib/types/gpu';
import type { HostHealthSnapshot, HostMetric, MonitoredHost } from '$lib/types/hostHealth';
import type { GpuGuest, HostSensorsResponse, SensorHost, SensorPoint } from '$lib/types/hostSensors';
import type { HostProviderSnapshot } from '$lib/types/hostProviders';
import type { MockupProfileId } from './contracts';
import { getMockupState } from './state';

/**
 * Tutorial data of the administrator hypervisor page: Nova allocation, Placement GPUs and measured hosts.
 * Read only. Collection times follow the real clock because the page hides readings older than 30 seconds.
 */
const ROOT = '/api/v1/admin/hypervisors';

interface MockHypervisor {
	id: string;
	name: string;
	service_host: string;
	host_ip: string;
	status: 'enabled' | 'disabled';
	disabled_reason: string | null;
	vcpus: number;
	vcpus_used: number;
	vcpus_allowed: number;
	memory_size_mb: number;
	memory_used_mb: number;
	local_disk_gb: number;
	local_disk_used_gb: number;
	running_vms: number;
	cpu_model: string;
	gpu?: { device_name: string; total: number; used: number };
}

const GIB = 1024;
const HOSTS: MockHypervisor[] = [
	{ id: 'mock-hypervisor-a', name: 'sample-hypervisor-a', service_host: 'sample-hypervisor-a', host_ip: '192.0.2.11', status: 'enabled', disabled_reason: null, vcpus: 64, vcpus_used: 96, vcpus_allowed: 256, memory_size_mb: 512 * GIB, memory_used_mb: 384 * GIB, local_disk_gb: 1787, local_disk_used_gb: 240, running_vms: 14, cpu_model: 'EPYC-Rome' },
	{ id: 'mock-hypervisor-b', name: 'sample-hypervisor-b', service_host: 'sample-hypervisor-b', host_ip: '192.0.2.12', status: 'disabled', disabled_reason: 'Sample maintenance', vcpus: 64, vcpus_used: 12, vcpus_allowed: 256, memory_size_mb: 512 * GIB, memory_used_mb: 48 * GIB, local_disk_gb: 1787, local_disk_used_gb: 80, running_vms: 3, cpu_model: 'EPYC-Rome' },
	{ id: 'mock-hypervisor-gpu', name: 'sample-hypervisor-gpu', service_host: 'sample-hypervisor-gpu', host_ip: '192.0.2.21', status: 'enabled', disabled_reason: null, vcpus: 128, vcpus_used: 112, vcpus_allowed: 128, memory_size_mb: 1024 * GIB, memory_used_mb: 896 * GIB, local_disk_gb: 3575, local_disk_used_gb: 1900, running_vms: 6, cpu_model: 'Icelake-Server', gpu: { device_name: 'NVIDIA A10', total: 8, used: 6 } },
];

export function mockAdminHosts(method: string, path: string, profile: MockupProfileId): unknown | undefined {
	if (profile !== 'admin' || method !== 'GET') return undefined;
	if (path === ROOT) return HOSTS.map(listed);
	if (path === '/api/v1/admin/gpu-hosts') return gpuHosts();
	if (path === '/api/v1/admin/host-health') return hostHealth();
	if (path === '/api/v1/admin/host-sensors') return hostSensors();
	if (path === '/api/v1/admin/host-providers') return hostProviders();
	const item = path.match(/^\/api\/v1\/admin\/hypervisors\/([^/]+)$/);
	if (!item) return undefined;
	const host = HOSTS.find((row) => row.id === decodeURIComponent(item[1]));
	if (!host) throw new ApiError(404, 'Hypervisor not found.');
	return detail(host);
}

/** One host provided by an organization, the others owned by the platform. */
function hostProviders(): HostProviderSnapshot {
	return {
		hosts: [{ host_id: 'mock-hypervisor-gpu', host_name: 'sample-hypervisor-gpu', provider_domain_id: 'mock-domain-research', updated_by_user_id: null, updated_at: '2026-12-01T00:00:00Z' }],
		external_servers: [],
		domains: [{ id: 'mock-domain-research', name: 'Sample Research', selectable: true }],
		domains_complete: true,
	};
}

function listed(host: MockHypervisor) {
	const { gpu: _gpu, ...row } = host;
	return { ...row, state: 'up', memory_allowed_mb: host.memory_size_mb, collected_at: new Date().toISOString() };
}

function detail(host: MockHypervisor) {
	const now = new Date().toISOString();
	const { name, memory_size_mb, memory_used_mb, local_disk_gb, local_disk_used_gb } = host;
	return {
		...listed(host), hypervisor_hostname: name, hypervisor_type: 'QEMU', hypervisor_version: 8002002,
		host_time: now, uptime: '21 days, 4:12', service_id: `mock-service-${host.id}`, service_updated_at: now, service_state: 'up', forced_down: false,
		memory_mb: memory_size_mb, memory_mb_used: memory_used_mb, local_gb: local_disk_gb, local_gb_used: local_disk_used_gb, cpu_info: null,
		// Only the sample instances that the instance page also places here; the VM count includes others.
		servers: getMockupState().admin.instances
			.filter((server) => server.host === host.service_host)
			.map(({ id, name: serverName, status, project_id, flavor }) => ({ id, name: serverName, status, project_id, flavor })),
	};
}

function gpuHosts(): GpuResponse {
	const hosts = HOSTS.flatMap((host): AggregatedHost[] => {
		if (!host.gpu) return [];
		const { device_name, total, used } = host.gpu;
		const gpus = Array.from({ length: total }, (_, index): GpuDevice => ({
			provider_name: `${host.name}_pci_0000_${(index + 1).toString(16).padStart(2, '0')}_00_0`, provider_uuid: `mock-gpu-${index}`,
			pci_address: `0000:${(index + 1).toString(16).padStart(2, '0')}:00.0`, resource_class: 'CUSTOM_PCI_10DE_2236',
			vendor_id: '10de', vendor_name: 'NVIDIA', device_id: '2236', device_name, total: 1, used: index < used ? 1 : 0, allocation_ratio: 1, reserved: 0,
		}));
		return [{ name: host.name, gpus, gpu_groups: [{ device_name, vendor_name: 'NVIDIA', total, used }], gpu_total: total, gpu_used: used }];
	});
	const total = hosts.reduce((sum, host) => sum + host.gpu_total, 0);
	const used = hosts.reduce((sum, host) => sum + host.gpu_used, 0);
	return {
		collected_at: new Date().toISOString(), unread_hosts: [],
		hosts: hosts.map(({ name, gpus, gpu_total, gpu_used }) => ({ name, uuid: `mock-provider-${name}`, gpus, gpu_total, gpu_used })),
		aggregated_hosts: hosts,
		summary: { total_hosts: hosts.length, total_gpus: total, used_gpus: used, available_gpus: total - used },
		gpu_types: hosts.flatMap((host) => host.gpu_groups.map((group) => ({ device_name: group.device_name, vendor: group.vendor_name, total: group.total, used: group.used }))),
	};
}

/** A gentle repeating curve sampled every 10 seconds, so each refresh continues the previous trend. */
function metric(unit: HostMetric['unit'], base: number, swing: number, phase: number, now: number): HostMetric {
	const latest = Math.floor(now / 10_000) * 10;
	const series = Array.from({ length: 30 }, (_, index) => {
		const ts = latest - (29 - index) * 10;
		return { ts, value: Math.round((base + swing * Math.sin(ts / 45 + phase)) * 10) / 10 };
	});
	return { value: series.at(-1)!.value, unit, series };
}

function observed(name: string, role: MonitoredHost['role'], address: string, heartbeat: string | null, load: [cpu: number, memory: number, disk: number], index: number, now: number): MonitoredHost {
	const at = new Date(now).toISOString();
	return {
		id: `${role}:${name}`, name, role, address,
		reachability: { status: 'up', checked_at: at, latency_ms: 1.4 + index * 0.3, error: null },
		heartbeat: { status: heartbeat ? 'up' : 'unknown', updated_at: heartbeat ? at : null, source: heartbeat },
		metrics: {
			cpu: metric('%', load[0], load[0] / 5, index, now), memory: metric('%', load[1], 1.5, index + 1, now), disk: metric('%', load[2], 0.2, index + 2, now),
			network_rx: metric('B/s', 4_200_000 * (index + 1), 900_000, index, now), network_tx: metric('B/s', 2_600_000 * (index + 1), 600_000, index + 3, now),
		},
		metrics_error: null, interfaces: null, interfaces_omitted: null,
	};
}

function hostHealth(): HostHealthSnapshot {
	const now = Date.now();
	const unreachable = observed('sample-storage-b', 'storage', '192.0.2.42', null, [0, 0, 0], 6, now);
	unreachable.reachability = { status: 'down', checked_at: new Date(now).toISOString(), latency_ms: null, error: 'probe_timeout' };
	for (const value of Object.values(unreachable.metrics)) Object.assign(value, { value: null, series: [] });
	return {
		enabled: true, interval_seconds: 10, collected_at: new Date(now).toISOString(), stale: false, error: null,
		hosts: [
			observed('sample-hypervisor-a', 'compute', '192.0.2.11', 'nova-compute', [22, 58, 41], 0, now),
			observed('sample-hypervisor-b', 'compute', '192.0.2.12', 'nova-compute', [4, 17, 38], 1, now),
			observed('sample-hypervisor-gpu', 'compute', '192.0.2.21', 'nova-compute', [47, 71, 63], 2, now),
			observed('sample-controller-1', 'controller', '192.0.2.31', 'nova-scheduler', [18, 46, 35], 3, now),
			observed('sample-controller-2', 'controller', '192.0.2.32', 'nova-scheduler', [15, 44, 33], 4, now),
			observed('sample-storage-a', 'storage', '192.0.2.41', null, [11, 62, 57], 5, now),
			unreachable,
		],
	};
}

/** One hour at the real endpoint's 1-minute grid. */
function hour(base: number, swing: number, phase: number, now: number): SensorPoint[] {
	const latest = Math.floor(now / 60_000) * 60;
	return Array.from({ length: 61 }, (_, index) => {
		const ts = latest - (60 - index) * 60;
		return { ts, value: Math.round((base + swing * Math.sin(ts / 420 + phase)) * 10) / 10 };
	});
}

function hostSensors(): HostSensorsResponse {
	const now = Date.now();
	const sensors = (name: string, address: string, base: number, phase: number): SensorHost => {
		const series = hour(base, 4, phase, now);
		const value = series.at(-1)!.value;
		const reading = (chip: string, sensor: string, label: string | null, degrees: number | null, cpu_package = false) => ({ chip, chip_id: `sample_${chip}_0`, sensor, label, value: degrees, cpu_package });
		return {
			address, name, cpu: { value, packages: 1, series },
			sensors: [reading('coretemp', 'temp1', 'Package id 0', value, true), reading('coretemp', 'temp2', 'Core 0', base - 3), reading('coretemp', 'temp3', 'Core 1', base - 5), reading('nvme', 'temp1', 'Composite', 41)],
		};
	};
	const gpu = (index: number, base: number, load: number) => {
		const temperature_series = hour(base, 3, index, now);
		const utilization_series = hour(load, 6, index, now);
		return { index: String(index), model: 'NVIDIA A10', temperature: temperature_series.at(-1)!.value, utilization: utilization_series.at(-1)!.value, temperature_series, utilization_series };
	};
	// Six allocated GPUs, as Placement reports: four measured and two in a server without a collector.
	const guests: GpuGuest[] = [
		{ id: 'mock-gpu-guest-a', name: 'sample-training', host: 'sample-hypervisor-gpu', status: 'ACTIVE', gpu_count: 4, gpus: [gpu(0, 71, 90), gpu(1, 68, 88), gpu(2, 66, 85), gpu(3, 52, 20)], reason: null },
		{ id: 'mock-gpu-guest-b', name: 'sample-notebook', host: 'sample-hypervisor-gpu', status: 'ACTIVE', gpu_count: 2, gpus: [], reason: 'no_collector' },
	];
	return {
		collected_at: new Date(now).toISOString(), range_seconds: 3600, step_seconds: 60,
		sources: { temperature: true, gpu: true, instances: true },
		hosts: [...HOSTS.map((host, index) => sensors(host.service_host, host.host_ip, 48 + index * 6, index)), sensors('sample-controller-1', '192.0.2.31', 44, 3), sensors('sample-controller-2', '192.0.2.32', 43, 4)],
		guests,
	};
}
