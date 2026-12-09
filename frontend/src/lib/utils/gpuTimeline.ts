import type { MetricPoint } from '$lib/types/gpuReservation';

const HOUR = 60 * 60 * 1000;
const DAY = 24 * HOUR;

export type TimelineRange = '1d' | '3d' | '1w';

/** Past is shown as measured history; future as reservations only. */
const RANGES: Record<TimelineRange, { past: number; future: number; tick: number }> = {
	'1d': { past: 12 * HOUR, future: 12 * HOUR, tick: 3 * HOUR },
	'3d': { past: DAY, future: 2 * DAY, tick: 6 * HOUR },
	'1w': { past: 2 * DAY, future: 5 * DAY, tick: 12 * HOUR },
};

export interface TimelineWindow {
	start: number;
	end: number;
	now: number;
	tick: number;
}

export function timelineWindow(range: TimelineRange, now: number): TimelineWindow {
	const spec = RANGES[range];
	return { start: now - spec.past, end: now + spec.future, now, tick: spec.tick };
}

export interface TimelineTick {
	at: number;
	/** Local midnight; carries a date label, others only an hour label. */
	major: boolean;
}

export function timelineTicks(window: TimelineWindow): TimelineTick[] {
	const ticks: TimelineTick[] = [];
	const first = new Date(window.start);
	first.setMinutes(0, 0, 0);
	let at = first.getTime();
	// Align to the tick size in local time so labels fall on round hours.
	while (new Date(at).getHours() % (window.tick / HOUR) !== 0) at += HOUR;
	for (; at <= window.end; at += window.tick) {
		if (at < window.start) continue;
		ticks.push({ at, major: new Date(at).getHours() === 0 });
	}
	return ticks;
}

export function percentAt(at: number, window: TimelineWindow): number {
	return ((at - window.start) / (window.end - window.start)) * 100;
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
