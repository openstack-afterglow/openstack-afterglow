import type { GpuReservation, MetricPoint, ResidentLaneMetrics, TimelineMetricKey, TimelineMetrics } from '$lib/types/gpuReservation';

const HOUR = 60 * 60 * 1000;
const DAY = 24 * HOUR;

export const TIMELINE_RANGES = ['6h', '1d', '3d', '1w', '2w', '4w'] as const;
export type TimelineRange = (typeof TIMELINE_RANGES)[number];

/** Past is shown as measured history; future as reservations only. */
const RANGES: Record<TimelineRange, { past: number; future: number; tick: number }> = {
	'6h': { past: 2 * HOUR, future: 4 * HOUR, tick: HOUR },
	'1d': { past: 12 * HOUR, future: 12 * HOUR, tick: 3 * HOUR },
	'3d': { past: DAY, future: 2 * DAY, tick: 6 * HOUR },
	'1w': { past: 2 * DAY, future: 5 * DAY, tick: 6 * HOUR },
	'2w': { past: 5 * DAY, future: 9 * DAY, tick: 12 * HOUR },
	'4w': { past: 14 * DAY, future: 14 * DAY, tick: 2 * DAY },
};

export interface TimelineWindow {
	start: number;
	end: number;
	now: number;
	tick: number;
}

export function timelineWindow(range: TimelineRange, now: number, offset = 0): TimelineWindow {
	const spec = RANGES[range];
	return { start: now + offset - spec.past, end: now + offset + spec.future, now, tick: spec.tick };
}

export interface TimelineTick {
	at: number;
	/** Local midnight; carries a date label, others only an hour label. */
	major: boolean;
}

export function timelineTicks(window: TimelineWindow): TimelineTick[] {
	const ticks: TimelineTick[] = [];
	const first = new Date(window.start);
	if (window.tick >= DAY) first.setHours(0, 0, 0, 0);
	else first.setMinutes(0, 0, 0);
	let at = first.getTime();
	if (window.tick >= DAY) {
		while (first.getTime() < window.start) first.setDate(first.getDate() + 1);
		for (; first.getTime() <= window.end; first.setDate(first.getDate() + window.tick / DAY)) {
			ticks.push({ at: first.getTime(), major: true });
		}
	} else {
		// Walk actual hours with local labels so daylight-saving transitions retain midnight ticks.
		for (; at <= window.end; at += HOUR) {
			const hour = new Date(at).getHours();
			if (at >= window.start && hour % (window.tick / HOUR) === 0) ticks.push({ at, major: hour === 0 });
		}
	}
	return ticks;
}

export function percentAt(at: number, window: TimelineWindow): number {
	return ((at - window.start) / (window.end - window.start)) * 100;
}

/** Display shorthand for a reported IPv4 address, never an invented internal address. */
export function residentIpSuffix(address?: string | null): string {
	return address?.match(/^\d{1,3}\.\d{1,3}\.\d{1,3}(\.\d{1,3})$/)?.[1] ?? '';
}

export interface TimelineBlock {
	left: number;
	width: number;
	clippedStart: boolean;
	clippedEnd: boolean;
}

/** Position of a reservation on the axis, or null when it lies fully outside it. */
export function clipBlock(startsAt: string, endsAt: string, window: TimelineWindow): TimelineBlock | null {
	const start = Date.parse(startsAt);
	const end = Date.parse(endsAt);
	if (!Number.isFinite(start) || !Number.isFinite(end) || end <= window.start || start >= window.end) return null;
	const left = Math.max(start, window.start);
	const right = Math.min(end, window.end);
	return {
		left: percentAt(left, window),
		width: ((right - left) / (window.end - window.start)) * 100,
		clippedStart: start < window.start,
		clippedEnd: end > window.end,
	};
}

export interface Sparkline {
	line: string[];
	area: string[];
}

/**
 * SVG paths for a 0..max series on a viewBox of `width` x `height`.
 * A gap longer than three sample steps breaks the path so missing data is never drawn as a value.
 */
export function sparkline(
	series: MetricPoint[],
	window: TimelineWindow,
	width: number,
	height: number,
	options: { max?: number; stepSeconds?: number } = {},
): Sparkline {
	const max = options.max ?? 100;
	const gap = (options.stepSeconds ?? 60) * 3;
	const x = (ts: number) => ((ts * 1000 - window.start) / (window.end - window.start)) * width;
	const y = (value: number) => height - (Math.min(Math.max(value, 0), max) / max) * height;
	const runs: MetricPoint[][] = [];
	for (const point of series) {
		if (!Number.isFinite(point.ts) || !Number.isFinite(point.value)) continue;
		if (point.ts * 1000 < window.start || point.ts * 1000 > window.end) continue;
		const run = runs[runs.length - 1];
		if (run && point.ts - run[run.length - 1].ts <= gap) run.push(point);
		else runs.push([point]);
	}
	const line: string[] = [];
	const area: string[] = [];
	for (const run of runs) {
		const points = run.map((point) => `${x(point.ts).toFixed(1)},${y(point.value).toFixed(1)}`);
		// A lone sample still needs width to be visible.
		const path = run.length === 1 ? [points[0], `${(x(run[0].ts) + 1).toFixed(1)},${y(run[0].value).toFixed(1)}`] : points;
		line.push(`M${path.join(' L')}`);
		const first = path[0].split(',')[0];
		const last = path[path.length - 1].split(',')[0];
		area.push(`M${first},${height} L${path.join(' L')} L${last},${height} Z`);
	}
	return { line, area };
}

export function latestValue(series: MetricPoint[] | undefined): number | null {
	if (!series?.length) return null;
	const last = series[series.length - 1];
	return Number.isFinite(last.value) ? last.value : null;
}

export function formatPercent(value: number | null): string {
	return value === null ? '—' : `${Math.round(value)}%`;
}

export function gpuIndexes(count: number): number[] {
	return Array.from({ length: count }, (_, index) => index);
}

export function bookingGpuLabels(row: GpuReservation): string {
	return (row.gpu_indices ?? gpuIndexes(row.gpu_count)).map((index) => `GPU ${index}`).join(', ');
}

function mergeMetrics(earlier: TimelineMetrics, later: TimelineMetrics): TimelineMetrics {
	const merged = { ...earlier };
	for (const key of Object.keys(later) as TimelineMetricKey[]) {
		const next = later[key];
		const prior = earlier[key]?.series;
		if (!next) continue;
		if (!prior?.length) merged[key] = next;
		else if (next.series.length) {
			const last = prior[prior.length - 1].ts;
			merged[key] = { ...next, series: [...prior, ...next.series.filter((point) => point.ts > last)] };
		}
	}
	return merged;
}

export function mergeResidentMetrics(earlier: ResidentLaneMetrics[], later: ResidentLaneMetrics[]): ResidentLaneMetrics[] {
	const byResident = new Map(earlier.map((lane) => [lane.resident_id, lane]));
	for (const lane of later) {
		const prior = byResident.get(lane.resident_id);
		if (!prior) {
			byResident.set(lane.resident_id, lane);
			continue;
		}
		const gpuMetrics = { ...prior.gpu_metrics };
		for (const [index, device] of Object.entries(lane.gpu_metrics ?? {})) {
			gpuMetrics[Number(index)] = mergeMetrics(gpuMetrics[Number(index)] ?? {}, device);
		}
		byResident.set(lane.resident_id, { ...lane, metrics: mergeMetrics(prior.metrics, lane.metrics), gpu_metrics: gpuMetrics });
	}
	return [...byResident.values()];
}
