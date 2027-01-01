import type { GpuGuest, GpuReading, HostSensorsResponse, NoDataReason, SensorHost, SensorPoint, SensorReading } from '$lib/types/hostSensors';
import { gpuFor, type HostRow, type HostSources } from './hostInventory';

const same = (a: string | null | undefined, b: string | null | undefined) => Boolean(a && b && a.trim().toLowerCase() === b.trim().toLowerCase());

/** The exporter Prometheus scrapes at one of this row's addresses, else the one reporting exactly its name. */
export function sensorsOf(row: HostRow, data: HostSensorsResponse | null): SensorHost | null {
	const addresses = [row.allocation?.host_ip, ...row.observations.map((host) => host.address)];
	const names = [row.allocation?.service_host, row.allocation?.name, ...row.observations.map((host) => host.name)];
	const hosts = data?.hosts ?? [];
	return hosts.find((host) => addresses.some((address) => same(address, host.address)))
		?? hosts.find((host) => names.some((name) => same(name, host.name))) ?? null;
}

export type Unavailable = 'loading' | 'failed' | 'stale';
/** Why no reading of a kind may be shown at all, whatever the host. */
export function sensorGap(sources: HostSources, kind: 'temperature' | 'gpu'): Unavailable | null {
	const { state, data } = sources.sensors;
	if (state === 'loading' || state === 'failed' || state === 'stale') return state;
	return data?.sources[kind] && (kind === 'temperature' || data.sources.instances) ? null : 'failed';
}

/** Spark joins its points, so only the samples after the last gap may be drawn. */
export function unbrokenTail(series: SensorPoint[]): number[] {
	const values = series.map((point) => point.value);
	return values.slice(values.lastIndexOf(null) + 1) as number[];
}

export interface GpuSummary {
	guests: GpuGuest[];
	/** GPUs owned by a server or in use according to Placement. */
	allocated: number;
	measured: number;
	/** Null while Placement has not answered for this host: unknown is not zero. */
	free: number | null;
	/** In use according to Placement, but no server on this host accounts for them. */
	unattributed: number;
	hottest: number | null;
	utilization: number | null;
	temperatureSeries: SensorPoint[];
	utilizationSeries: SensorPoint[];
	reasons: NoDataReason[];
}

const known = (values: (number | null)[]) => values.filter((value): value is number => value !== null);
const average = (values: number[]) => values.reduce((sum, value) => sum + value, 0) / values.length;

/** One value per moment, only where every measured GPU has one: a GPU that drops out must not look like cooling. */
function combine(gpus: GpuReading[], key: 'temperature_series' | 'utilization_series', merge: (values: number[]) => number): SensorPoint[] {
	const all = gpus.map((gpu) => gpu[key]).filter((series) => series.length);
	return (all[0] ?? []).map(({ ts }, index) => {
		const values = known(all.map((series) => series[index]?.value ?? null));
		return { ts, value: values.length === all.length ? merge(values) : null };
	});
}

/** Null for a row that cannot own GPUs: no Nova host, or a host without any. */
export function gpuSummary(row: HostRow, sources: HostSources): GpuSummary | null {
	if (!row.allocation) return null;
	const guests = (sources.sensors.data?.guests ?? []).filter((guest) => guest.host === row.allocation!.name);
	const placement = gpuFor(row.allocation, sources.gpu);
	if (!guests.length && placement.state === 'none') return null;
	const gpus = guests.flatMap((guest) => guest.gpus);
	const owned = guests.reduce((sum, guest) => sum + Math.max(guest.gpu_count, guest.gpus.length), 0);
	const used = placement.state === 'value' ? placement.host!.gpu_used : 0;
	const temperatures = known(gpus.map((gpu) => gpu.temperature));
	const utilizations = known(gpus.map((gpu) => gpu.utilization));
	return {
		guests,
		allocated: Math.max(owned, used),
		measured: gpus.length,
		free: placement.state === 'value' ? Math.max(placement.host!.gpu_total - placement.host!.gpu_used, 0)
			: placement.state === 'none' ? 0 : null,
		unattributed: Math.max(used - owned, 0),
		hottest: temperatures.length ? Math.max(...temperatures) : null,
		utilization: utilizations.length ? average(utilizations) : null,
		temperatureSeries: combine(gpus, 'temperature_series', (values) => Math.max(...values)),
		utilizationSeries: combine(gpus, 'utilization_series', average),
		reasons: [...new Set(guests.flatMap((guest) => guest.reason ?? []))],
	};
}

/** Sensors other than the CPU package, one group per chip in the order the backend sorted them. */
export function otherChips(host: SensorHost): { id: string; chip: string; sensors: SensorReading[] }[] {
	const groups = new Map<string, { id: string; chip: string; sensors: SensorReading[] }>();
	for (const sensor of host.sensors) {
		if (sensor.cpu_package) continue;
		const group = groups.get(sensor.chip_id) ?? { id: sensor.chip_id, chip: sensor.chip, sensors: [] };
		group.sensors.push(sensor);
		groups.set(sensor.chip_id, group);
	}
	return [...groups.values()];
}
