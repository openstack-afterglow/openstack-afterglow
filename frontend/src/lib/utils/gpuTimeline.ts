import type { GpuReservation, MetricPoint } from '$lib/types/gpuReservation';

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

/** About 24 hours on wide screens, with a readable and draggable minimum everywhere. */
export function timelineHourWidth(availableWidth: number): number {
	return Math.max(44, Math.floor(availableWidth / 24));
}

/** Stable rolling 24-hour request keys, with a day of reserve on either side. */
export function bookingHistoryWindows(from: number, to: number, anchor: number, earliest: number): [number, number][] {
	const start = Math.max(from - DAY, earliest);
	const end = Math.min(to + DAY, anchor);
	const windows: [number, number][] = [];
	if (end <= start) return windows;
	for (let day = anchor + Math.floor((start - anchor) / DAY) * DAY; day < end; day += DAY) {
		windows.push([Math.max(earliest, day), Math.min(anchor, day + DAY)]);
	}
	return windows;
}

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
	if (window.tick >= DAY) {
		first.setHours(0, 0, 0, 0);
		// Counted from a fixed day, so that the labels stay where they are while the window moves.
		for (; first.getTime() <= window.end; first.setDate(first.getDate() + 1)) {
			const day = Date.UTC(first.getFullYear(), first.getMonth(), first.getDate()) / DAY;
			if (first.getTime() >= window.start && day % (window.tick / DAY) === 0) ticks.push({ at: first.getTime(), major: true });
		}
	} else {
		// Subtract rather than setting the local clock: the second 01:xx in a DST fold stays the second hour.
		first.setTime(first.getTime() - first.getMinutes() * 60_000 - first.getSeconds() * 1000 - first.getMilliseconds());
		let at = first.getTime();
		// Walk actual hours with local labels so daylight-saving transitions retain midnight ticks.
		for (; at <= window.end; at += Math.min(window.tick, HOUR)) {
			const date = new Date(at);
			if (at >= window.start && (date.getHours() * HOUR + date.getMinutes() * 60_000) % window.tick === 0) {
				ticks.push({ at, major: date.getHours() === 0 && date.getMinutes() === 0 });
			}
		}
	}
	return ticks;
}

export function percentAt(at: number, window: TimelineWindow): number {
	return ((at - window.start) / (window.end - window.start)) * 100;
}

/** Only searchable hardware attributes, never an instance name or address. */
export function matchesTimelineSpec(
	query: string, models: readonly { model: string; count: number }[], count: number,
	compute: { vcpus: number | null; ram_mb: number | null } | null, labels: readonly string[], locale: string,
): boolean {
	const normalize = (value: string) => value.normalize('NFKC').toLocaleLowerCase(locale).replace(/[^\p{L}\p{N}.]+/gu, ' ').trim();
	const tokens = normalize(query).split(/\s+/).filter(Boolean);
	const text = normalize([
		...models.map((model) => `${model.model} ${model.count} GPU`), `${count} GPU`, ...labels,
		...(compute?.vcpus != null ? [`${compute.vcpus} vCPU`] : []),
		...(compute?.ram_mb != null ? [`${compute.ram_mb / 1024} GiB GB RAM`, `${compute.ram_mb} MiB MB`] : []),
	].join(' '));
	const specWords = text.split(' ');
	return tokens.every((token) => /^\d+(?:\.\d+)?$/.test(token) ? specWords.includes(token) : text.includes(token));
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

export const HARDWARE_SORT_KEYS = ['cpu', 'memory', 'totalVram', 'singleVram', 'gpus'] as const;
export type HardwareSortKey = (typeof HARDWARE_SORT_KEYS)[number];
export type HardwareSort = Record<HardwareSortKey, number | null>;

export function compareHardware(a: HardwareSort, b: HardwareSort, key: HardwareSortKey | 'hardware', ascending: boolean): number {
	for (const field of key === 'hardware' ? HARDWARE_SORT_KEYS : [key]) {
		const left = a[field];
		const right = b[field];
		if (left === right) continue;
		if (left === null) return 1;
		if (right === null) return -1;
		return ascending ? left - right : right - left;
	}
	return 0;
}

export function vramSortValues(count: number, values: readonly (number | null)[]): Pick<HardwareSort, 'totalVram' | 'singleVram'> {
	if (!count) return { totalVram: 0, singleVram: 0 };
	if (values.length !== count || !values.every((value): value is number => value !== null && Number.isFinite(value) && value > 0)) {
		return { totalVram: null, singleVram: null };
	}
	return { totalVram: values.reduce((sum, value) => sum + value, 0), singleVram: Math.max(...values) };
}

export const MIN_TIMELINE_ZOOM = 0.2;
export const MAX_TIMELINE_ZOOM = 6;
export const clampTimelineZoom = (zoom: number): number => Math.max(MIN_TIMELINE_ZOOM, Math.min(MAX_TIMELINE_ZOOM, Number.isFinite(zoom) ? zoom : 1));

export function timelineZoomStart(start: number, anchor: number, oldScale: number, newScale: number): number {
	return start + anchor * (1 / oldScale - 1 / newScale);
}

export function timelineTickSize(hourWidth: number): number {
	return ([1 / 4, 1 / 2, 1, 2, 3, 6, 12, 24, 48].find((hours) => hours * hourWidth >= 44) ?? 48) * HOUR;
}

export function timelineHistoryResolution(span: number): TimelineRange {
	return span <= 12 * HOUR ? '6h' : span <= 36 * HOUR ? '1d' : span <= 4 * DAY ? '3d' : '1w';
}

/** The width a short booking is widened to, so that it can still be pointed at, when there is room. */
export const MIN_BLOCK_PX = 8;

/**
 * The drawn width of each block of one track, in the unit of `left` and `width` (the exact span of time).
 * A short block is widened to `minimum` only as far as the next block of the track or the next boundary
 * (the present, the end of the axis); without that room it keeps its exact width, so that it never
 * reaches into its neighbour.
 */
export function blockWidths(
	blocks: readonly { left: number; width: number }[], boundaries: readonly number[], minimum = MIN_BLOCK_PX,
): number[] {
	return blocks.map((block, index) => {
		let wall = Infinity;
		for (const boundary of boundaries) if (boundary > block.left) wall = Math.min(wall, boundary);
		blocks.forEach((other, at) => { if (at !== index && other.left >= block.left) wall = Math.min(wall, other.left); });
		return Math.max(block.width, Math.min(minimum, wall - block.left));
	});
}

/** Room a booking keeps for its name when almost all of it has scrolled out on the left. */
const LEAD_ROOM = 48;

/** How far the name of a bar moves right so that it starts in the visible part of the track. */
export function hiddenLead(visibleLeft: number, left: number, width: number): number {
	return Math.max(0, Math.min(visibleLeft - left, width - LEAD_ROOM));
}
