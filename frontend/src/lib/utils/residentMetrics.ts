import type { CollectedMetricKey, HistoryLane, HistoryMetricKey, HistoryResponse, HistorySeries, HistoryStatus } from '$lib/types/gpuReservation';
import type { TimelineRange } from './gpuTimeline';

/** What the calendar can draw. A second line of the same graph is dashed and has the same unit. */
export interface ResidentGraph {
	key: string;
	/** `gpu`: one value for each GPU and a total. `machine`: only for the machine as a whole. */
	scope: 'gpu' | 'machine';
	metrics: readonly [CollectedMetricKey] | readonly [CollectedMetricKey, CollectedMetricKey];
	/** Fixed upper end of the scale; without it the largest value that is loaded decides. */
	max?: number;
}

export const RESIDENT_GRAPHS = [
	{ key: 'use', scope: 'gpu', metrics: ['gpu_util', 'gpu_mem'], max: 100 },
	{ key: 'vram', scope: 'gpu', metrics: ['gpu_mem_used', 'gpu_mem_total'] },
	{ key: 'power', scope: 'gpu', metrics: ['gpu_power', 'gpu_power_limit'] },
	{ key: 'temperature', scope: 'gpu', metrics: ['gpu_temp', 'gpu_mem_temp'], max: 100 },
	{ key: 'clock', scope: 'gpu', metrics: ['gpu_clock', 'gpu_mem_clock'] },
	{ key: 'fan', scope: 'gpu', metrics: ['gpu_fan'], max: 100 },
	{ key: 'throttle', scope: 'gpu', metrics: ['gpu_throttle'], max: 100 },
	{ key: 'cpu', scope: 'machine', metrics: ['cpu', 'memory'], max: 100 },
	{ key: 'load', scope: 'machine', metrics: ['load'] },
	{ key: 'cpuTemperature', scope: 'machine', metrics: ['cpu_temp'], max: 100 },
	{ key: 'cpuPower', scope: 'machine', metrics: ['cpu_power'] },
	{ key: 'disk', scope: 'machine', metrics: ['disk_usage'], max: 100 },
	{ key: 'diskTraffic', scope: 'machine', metrics: ['disk_read', 'disk_write'] },
	{ key: 'network', scope: 'machine', metrics: ['network_rx', 'network_tx'] },
] as const satisfies readonly ResidentGraph[];
export type ResidentGraphKey = (typeof RESIDENT_GRAPHS)[number]['key'];

export function residentGraph(key: string | null | undefined): ResidentGraph {
	return RESIDENT_GRAPHS.find((graph) => graph.key === key) ?? RESIDENT_GRAPHS[0];
}

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
/** Seconds per value, and how much of the calendar one request covers: about 300 values for every zoom level. */
export const HISTORY_TILES: Record<TimelineRange, { step: number; span: number }> = {
	'6h': { step: 120, span: 12 * HOUR },
	'1d': { step: 300, span: 24 * HOUR },
	'3d': { step: 900, span: 72 * HOUR },
	'1w': { step: 1800, span: 168 * HOUR },
	'2w': { step: 3600, span: 336 * HOUR },
	'4w': { step: 7200, span: 672 * HOUR },
};

export interface HistoryTile {
	/** Epoch milliseconds of the first value, and the distance between two values. */
	start: number;
	step: number;
	/** The whole period that was asked for, also the part that has not happened yet. */
	end: number;
	count: number;
	lanes: ReadonlyMap<string, HistoryLane>;
}

export const SHARED_PARTS = ['shared_gpu', 'shared_system', 'shared_free'] as const;

/**
 * One pool shared by CPU and GPU: its parts as measurements of the machine, and the share of a single GPU where a
 * dedicated GPU would show its VRAM. What was not measured stays null.
 */
export function withSharedMemory(lane: HistoryLane): HistoryLane {
	const split = lane.memory_split;
	if (!split) return lane;
	const { gpu, system, total } = split;
	const length = Math.max(gpu.values.length, system.values.length, total.values.length);
	const derive = (unit: string, value: (index: number) => number | null): HistorySeries => {
		const values = Array.from({ length }, (_, index) => value(index));
		return values.some((item) => item !== null) ? { unit, status: 'available', values }
			: { unit, status: gpu.status === 'available' ? 'not_collected' : gpu.status, values: [] };
	};
	const parts = {
		shared_gpu: derive('B', (index) => gpu.values[index] ?? null),
		shared_system: derive('B', (index) => system.values[index] ?? null),
		shared_free: derive('B', (index) => {
			const [held, rest, pool] = [gpu.values[index], system.values[index], total.values[index]];
			return held == null || rest == null || pool == null ? null : Math.max(0, pool - held - rest);
		}),
	};
	const gpu_metrics = { ...lane.gpu_metrics };
	if (lane.gpu_count === 1) {
		const shown = { ...gpu_metrics[0] };
		const own = {
			gpu_mem: derive('%', (index) => {
				const [held, pool] = [gpu.values[index], total.values[index]];
				return held == null || !pool ? null : Math.round(held / pool * 1000) / 10;
			}),
			gpu_mem_used: parts.shared_gpu,
			gpu_mem_total: derive('B', (index) => total.values[index] ?? null),
		};
		for (const [metric, series] of Object.entries(own) as [HistoryMetricKey, HistorySeries][]) {
			if (shown[metric]?.status !== 'available') shown[metric] = series;
		}
		gpu_metrics[0] = shown;
	}
	const metrics = { ...lane.metrics, ...parts };
	if (lane.gpu_count === 1) for (const metric of ['gpu_mem', 'gpu_mem_used', 'gpu_mem_total'] as const) {
		if (metrics[metric]?.status !== 'available' && gpu_metrics[0][metric]) metrics[metric] = gpu_metrics[0][metric];
	}
	return { ...lane, metrics, gpu_metrics };
}

export function historyTile(answer: HistoryResponse, index: number, range: TimelineRange): HistoryTile {
	const { span } = HISTORY_TILES[range];
	return {
		start: answer.start * 1000, step: answer.step_s * 1000, end: (index + 1) * span, count: answer.count,
		lanes: new Map(answer.lanes.map((lane) => [lane.resident_id, withSharedMemory(lane)])),
	};
}

/** Tiles between two times: first those that are visible, then one on each side. Nothing is measured after `now`. */
export function historyTilesFor(range: TimelineRange, from: number, to: number, earliest: number, now: number): number[] {
	const { span } = HISTORY_TILES[range];
	const index = (at: number) => Math.floor(at / span);
	const first = index(Math.max(from, earliest));
	const last = index(Math.min(to, now) - 1);
	const visible = Array.from({ length: Math.max(0, last - first + 1) }, (_, position) => last - position);
	return [...visible, last + 1, first - 1].filter((tile, position, all) =>
		all.indexOf(tile) === position && tile <= index(now - 1) && tile >= index(earliest) && last >= first - 1);
}

export function laneSeries(lane: HistoryLane | undefined, metric: HistoryMetricKey, gpu?: number): HistorySeries | undefined {
	return (gpu === undefined ? lane?.metrics : lane?.gpu_metrics[gpu])?.[metric];
}

export function lastValue(series: HistorySeries | undefined): number | null {
	return series?.values.findLast((value) => value !== null) ?? null;
}

/** The value at a time, or null in a gap. */
export function valueAt(tiles: ReadonlyMap<number, HistoryTile>, id: string, metric: HistoryMetricKey, at: number, gpu?: number): number | null {
	for (const tile of tiles.values()) {
		if (at < tile.start || at >= tile.end) continue;
		return laneSeries(tile.lanes.get(id), metric, gpu)?.values[Math.floor((at - tile.start) / tile.step)] ?? null;
	}
	return null;
}

/** Why nothing is drawn for a lane in these tiles; null when something is, or when they are not loaded yet. */
export function missingReason(tiles: Iterable<HistoryTile>, id: string, metric: HistoryMetricKey, gpu?: number): Exclude<HistoryStatus, 'available'> | null {
	let reason: Exclude<HistoryStatus, 'available'> | null = null;
	for (const tile of tiles) {
		const status = laneSeries(tile.lanes.get(id), metric, gpu)?.status ?? 'not_collected';
		if (status === 'available') return null;
		// "Does not provide" is only certain when no part says that nobody asked.
		if (reason === null || status !== 'not_provided') reason = status;
	}
	return reason;
}

/** The next round number, so that the scale can be read without leaving much of the graph empty above the values. */
export function niceMax(value: number, unit: string): number {
	if (!(value > 0)) return 1;
	// Bytes are read in powers of 1024, so their round numbers are fractions of a power of two.
	if (unit.startsWith('B')) {
		const binary = 2 ** Math.floor(Math.log2(value));
		return binary * ([1, 1.25, 1.5, 1.75, 2].find((factor) => factor * binary >= value) ?? 2);
	}
	const power = 10 ** Math.floor(Math.log10(value));
	return power * ([1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 7.5, 8, 10].find((factor) => factor * power >= value) ?? 10);
}

/** A graph that shows a capacity ends exactly there, so that "full" is the top of the graph. */
export function graphMax(largest: number, graph: ResidentGraph, unit: string): number {
	return largest > 0 && graph.metrics.includes('gpu_mem_total') ? largest : niceMax(largest, unit);
}

/** The upper end of the scale, or 0 when nothing was measured and there is nothing to scale. */
export function scaleMax(tiles: Iterable<HistoryTile>, graph: ResidentGraph, perGpu: boolean, unit: string): number {
	if (graph.max) return graph.max;
	let largest = -1;
	const take = (series: HistorySeries | undefined) => { for (const value of series?.values ?? []) if (value !== null && value > largest) largest = value; };
	for (const tile of tiles) {
		for (const lane of tile.lanes.values()) {
			for (const metric of graph.metrics) {
				// One GPU is also the whole machine, so it is drawn on the scale of a single GPU.
				if (perGpu && lane.gpu_count > 1) for (const device of Object.values(lane.gpu_metrics)) take(device[metric]);
				else if (perGpu === (graph.scope === 'gpu' && lane.gpu_count <= 1)) take(lane.metrics[metric]);
			}
		}
	}
	return largest < 0 ? 0 : graphMax(largest, graph, unit);
}

/**
 * The shared pool as two stacked areas, one rectangle for each value: the system from 0, the GPU above it. Where the
 * split is unknown nothing is filled.
 */
export function stackPaths(
	gpu: readonly (number | null)[], system: readonly (number | null)[], total: readonly (number | null)[], height: number,
): { gpu: string; system: string } {
	const paths = { gpu: '', system: '' };
	for (let index = 0; index < total.length; index += 1) {
		const [held, rest, pool] = [gpu[index], system[index], total[index]];
		if (held == null || rest == null || !pool) continue;
		const y = (value: number) => (height - Math.min(Math.max(value, 0), pool) / pool * height).toFixed(1);
		paths.system += `M${index},${y(0)}V${y(rest)}h1V${y(0)}Z`;
		paths.gpu += `M${index},${y(rest)}V${y(rest + held)}h1V${y(rest)}Z`;
	}
	return paths;
}

export interface GraphPath { line: string; area: string }

/** One path over the values; it is interrupted where nothing was measured. X counts values, Y goes from `height` up to 0. */
export function graphPath(values: readonly (number | null)[], max: number, height: number): GraphPath {
	let line = '';
	let area = '';
	let start = -1;
	const y = (value: number) => (height - Math.min(Math.max(value, 0), max) / max * height).toFixed(1);
	for (let index = 0; index <= values.length; index += 1) {
		const value = values[index] ?? null;
		if (value !== null && start < 0) {
			start = index;
			line += `M${index},${y(value)}`;
			area += `M${index},${height}L${index},${y(value)}`;
		} else if (value !== null) {
			line += `L${index + 0.5},${y(value)}`;
			area += `L${index + 0.5},${y(value)}`;
		} else if (start >= 0) {
			// To the end of the last step, so that a single value is visible too.
			line += `L${index},${y(values[index - 1]!)}`;
			area += `L${index},${y(values[index - 1]!)}L${index},${height}Z`;
			start = -1;
		}
	}
	return { line, area };
}

const BINARY = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];

/** A value with its unit, exact enough to read and short enough for a narrow column. */
export function formatMeasure(value: number | null | undefined, unit: string, locale: string): string {
	if (value === null || value === undefined || !Number.isFinite(value)) return '—';
	const number = (shown: number, digits: number) => new Intl.NumberFormat(locale, { maximumFractionDigits: digits }).format(shown);
	if (unit === 'B' || unit === 'B/s') {
		let shown = value;
		let power = 0;
		while (Math.abs(shown) >= 1024 && power < BINARY.length - 1) { shown /= 1024; power += 1; }
		return `${number(shown, shown < 10 && power > 0 ? 1 : 0)} ${BINARY[power]}${unit.slice(1)}`;
	}
	if (unit === '%') return `${number(value, 0)}%`;
	return unit ? `${number(value, 0)} ${unit}` : number(value, 2);
}
