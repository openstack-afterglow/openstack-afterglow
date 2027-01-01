import type { AggregatedHost, GpuResponse } from '$lib/types/gpu';
import type { HostMetricKey, MonitoredHost } from '$lib/types/hostHealth';
import type { HostSensorsResponse } from '$lib/types/hostSensors';

/** One Nova hypervisor: what the scheduler has assigned, never what the machine is using. */
export interface HypervisorRow {
	id: string;
	name: string;
	/** Nova `service.host`: the exact name host-health observes compute nodes under. */
	service_host?: string | null;
	/** Nova `host_ip`: the address host-health probes. */
	host_ip?: string | null;
	/** When the backend read Nova; the list itself may be served from cache. */
	collected_at?: string | null;
	state: string;
	status: string;
	vcpus: number;
	vcpus_used: number;
	vcpus_allowed: number;
	memory_size_mb: number;
	memory_used_mb: number;
	memory_allowed_mb: number;
	local_disk_gb: number;
	local_disk_used_gb: number;
	running_vms: number;
	cpu_model?: string | null;
}

export type HostRole = MonitoredHost['role'];
/** Why a compute host appears in only one source. Only claimed once both sources answered. */
export type HostGap = 'notObserved' | 'notAllocated' | 'sharedServiceHost';

export interface HostRow {
	/** Stable across the arrival order of both sources, so open rows and focus survive. */
	key: string;
	/** Every native id of this host; an open row follows any of them. */
	ids: string[];
	name: string;
	roles: HostRole[];
	address: string | null;
	allocation: HypervisorRow | null;
	/** One host can be observed once per role (compute and controller on the same node). */
	observations: MonitoredHost[];
	/** The observation whose measurements the table shows. */
	observation: MonitoredHost | null;
	gap: HostGap | null;
}

const ROLE_ORDER: HostRole[] = ['compute', 'controller', 'storage'];
const METRIC_KEYS: HostMetricKey[] = ['cpu', 'memory', 'disk', 'network_rx', 'network_tx'];
const normalize = (value: string | null | undefined) => (value ?? '').trim().toLowerCase();

function countBy<T>(items: readonly T[], key: (item: T) => string): Map<string, number> {
	const counts = new Map<string, number>();
	for (const item of items) {
		const value = key(item);
		if (value) counts.set(value, (counts.get(value) ?? 0) + 1);
	}
	return counts;
}

/**
 * Join allocation and observation by the identity the backend uses for both.
 *
 * 1. Nova service host = observed compute name (exact, case-insensitive, as host-health groups services).
 * 2. The hypervisor name, for a cached list row without a service host and for configured targets.
 * 3. The node address, for a configured target that carries another name.
 *
 * A short name is never matched to a full name by guessing: two sites may both have `compute-1`. A value
 * shared by several hypervisors identifies none of them.
 */
export function joinHosts(
	hypervisors: readonly HypervisorRow[],
	observed: readonly MonitoredHost[],
	settled: { allocation: boolean; observation: boolean } = { allocation: true, observation: true },
): HostRow[] {
	const serviceHosts = countBy(hypervisors, (row) => normalize(row.service_host));
	const names = countBy(hypervisors, (row) => normalize(row.name));
	const addresses = countBy(hypervisors, (row) => normalize(row.host_ip));
	const byService = new Map<string, HypervisorRow>();
	const byName = new Map<string, HypervisorRow>();
	const byAddress = new Map<string, HypervisorRow>();
	for (const row of hypervisors) {
		if (serviceHosts.get(normalize(row.service_host)) === 1) byService.set(normalize(row.service_host), row);
		if (names.get(normalize(row.name)) === 1) byName.set(normalize(row.name), row);
		if (addresses.get(normalize(row.host_ip)) === 1) byAddress.set(normalize(row.host_ip), row);
	}

	const matched = new Map<string, MonitoredHost[]>();
	const alone = new Map<string, MonitoredHost[]>();
	for (const host of observed) {
		const name = normalize(host.name);
		const shared = (serviceHosts.get(name) ?? 0) > 1;
		const target = shared ? undefined : byService.get(name) ?? byName.get(name) ?? byAddress.get(normalize(host.address));
		const [groups, key] = target ? [matched, target.id] as const : [alone, name] as const;
		groups.set(key, [...(groups.get(key) ?? []), host]);
	}

	const rows: HostRow[] = [];
	const push = (key: string, allocation: HypervisorRow | null, group: MonitoredHost[]) => {
		const observations = group.toSorted((a, b) => ROLE_ORDER.indexOf(a.role) - ROLE_ORDER.indexOf(b.role));
		const observation = observations.find((host) => METRIC_KEYS.some((metric) => host.metrics[metric].value !== null))
			?? observations[0] ?? null;
		const roles = [...new Set<HostRole>([...(allocation ? ['compute' as const] : []), ...observations.map((host) => host.role)])];
		const shared = (serviceHosts.get(normalize(allocation?.service_host)) ?? 0) > 1 || (!allocation && (serviceHosts.get(key) ?? 0) > 1);
		rows.push({
			key, roles, allocation, observations, observation,
			ids: [...(allocation ? [allocation.id] : []), ...observations.map((host) => host.id)],
			name: allocation?.name || observations[0]?.name || key,
			address: allocation?.host_ip ?? observations[0]?.address ?? null,
			gap: !settled.allocation || !settled.observation ? null
				: shared ? 'sharedServiceHost'
				: allocation && !observations.length ? 'notObserved'
				: !allocation && roles.includes('compute') ? 'notAllocated' : null,
		});
	};
	for (const row of hypervisors) {
		const service = normalize(row.service_host) || normalize(row.name);
		push(!service || (serviceHosts.get(service) ?? 0) > 1 ? `${service}#${row.id}` : service, row, matched.get(row.id) ?? []);
	}
	for (const [name, group] of alone) push(name, null, group);

	// Order by the shared identity, not the displayed name: the display name can change when Nova answers.
	const rank = (row: HostRow) => Math.min(...row.roles.map((role) => ROLE_ORDER.indexOf(role)));
	return rows.sort((a, b) => rank(a) - rank(b) || a.key.localeCompare(b.key, 'en', { numeric: true }));
}

/** `partial`: the source answered but could not read every host. */
export type SourceState = 'loading' | 'current' | 'stale' | 'failed' | 'partial' | 'disabled' | 'unavailable';

export interface HostSources {
	allocation: SourceState;
	/** Rows from the last successful Nova read are present, whatever the latest attempt returned. */
	allocationKnown: boolean;
	gpu: GpuSource & { state: SourceState };
	/** Temperatures and guest GPU readings. `partial`: one of its reads failed; see `data.sources`. */
	sensors: { data: HostSensorsResponse | null; state: SourceState };
	observation: SourceState;
	/** Observed within the last 30 seconds: only then may a reading or a healthy status be shown. */
	verified: boolean;
}

/** Storage nodes run no Nova service: a heartbeat nobody sends is "not reported", not an unverified service. */
export const sendsHeartbeat = (host: MonitoredHost) => host.role !== 'storage' || host.heartbeat.source !== null;

export type HostOverall = 'down' | 'unknown' | 'blocked' | 'ok';

/**
 * The status column's sort and filter value: the worst thing any source currently reports. A source that is
 * stale, failed or silent about a host makes it `unknown`, never `ok`. Null while the answer is still loading.
 */
export function hostOverall(row: HostRow, sources: HostSources): HostOverall | null {
	const nova = sources.allocation === 'current' ? row.allocation : null;
	const observed = sources.verified ? row.observations : [];
	const signals = observed.flatMap((host) => sendsHeartbeat(host) ? [host.reachability.status, host.heartbeat.status] : [host.reachability.status]);
	if (nova?.state === 'down' || signals.includes('down')) return 'down';
	if (sources.allocation === 'loading' || sources.observation === 'loading') return null;
	const measured = sources.observation === 'disabled' || (observed.length > 0 && !signals.includes('unknown'));
	const compute = row.roles.includes('compute');
	if (!measured || sources.allocation !== 'current' || (compute && nova?.state !== 'up')) return 'unknown';
	return nova && nova.status !== 'enabled' ? 'blocked' : 'ok';
}

/** Nova reports zero for values it does not have; an empty total is "not reported", not a full or idle host. */
export function allocated(used: number | null | undefined, allowed: number | null | undefined, physical: number | null | undefined) {
	const total = allowed || physical || 0;
	return total > 0 && typeof used === 'number' ? { used, total } : null;
}

export type GpuState = 'loading' | 'failed' | 'unread' | 'none' | 'value';
export interface GpuSource {
	data: GpuResponse | null;
	failed: boolean;
}

/** Placement names a GPU host by its hypervisor name. "No GPU" is claimed only from a complete answer. */
export function gpuFor(row: HypervisorRow, source: GpuSource): { state: GpuState; host: AggregatedHost | null } {
	if (!source.data) return { state: source.failed ? 'failed' : 'loading', host: null };
	const host = source.data.aggregated_hosts?.find((item) => item.name === row.name) ?? null;
	if (source.data.unread_hosts?.includes(row.name)) return { state: 'unread', host };
	return { state: host && host.gpu_total > 0 ? 'value' : 'none', host };
}
