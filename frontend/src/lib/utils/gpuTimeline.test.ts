import { describe, expect, it } from 'vitest';
import { timelineZoomStart, timelineTickSize, clampTimelineZoom, compareHardware, vramSortValues, bookingHistoryWindows, clipBlock, formatPercent, latestValue, matchesTimelineSpec, timelineHourWidth, timelineTicks, timelineWindow, blockWidths, MIN_BLOCK_PX, MIN_TIMELINE_ZOOM, MAX_TIMELINE_ZOOM, hiddenLead } from './gpuTimeline';

const NOW = Date.parse('2026-12-09T12:00:00Z');

describe('timeline window', () => {
	it('shows history before now and future reservations after it', () => {
		const window = timelineWindow('3d', NOW);
		expect(window.now - window.start).toBe(24 * 60 * 60 * 1000);
		expect(window.end - window.now).toBe(2 * 24 * 60 * 60 * 1000);
	});

	it('can page a four-week view into history without moving the actual now marker', () => {
		const DAY = 86_400_000;
		const window = timelineWindow('4w', NOW, -28 * DAY);
		expect(window.now).toBe(NOW);
		expect(window.end).toBe(NOW - 14 * DAY);
		expect(window.end - window.start).toBe(28 * DAY);
		const ticks = timelineTicks(window);
		expect(ticks).toHaveLength(14);
		for (const tick of ticks) {
			expect(new Date(tick.at).getHours()).toBe(0);
			expect(tick.major).toBe(true);
		}
	});

	it('keeps the labels of a wide view on the same days while the view moves', () => {
		const DAY = 86_400_000;
		const days = (shift: number) => new Set(timelineTicks(timelineWindow('4w', NOW + shift)).map((item) => item.at));
		const first = days(0);
		for (const shift of [DAY, 3 * DAY, 5.5 * DAY]) {
			const moved = [...days(shift)].filter((at) => at <= Math.max(...first) && at >= Math.min(...first));
			expect(moved.length).toBeGreaterThan(8);
			expect(moved.every((at) => first.has(at))).toBe(true);
		}
	});

	it('places ticks on round local hours inside the window, marking local midnight as major', () => {
		const window = timelineWindow('1w', NOW);
		const ticks = timelineTicks(window);
		expect(ticks.length).toBeGreaterThan(8);
		for (const tick of ticks) {
			expect(tick.at).toBeGreaterThanOrEqual(window.start);
			expect(tick.at).toBeLessThanOrEqual(window.end);
			expect(new Date(tick.at).getHours() % 6).toBe(0);
			expect(tick.major).toBe(new Date(tick.at).getHours() === 0);
		}
	});
});

describe('reservation blocks', () => {
	const window = timelineWindow('1d', NOW);

	it('clips a block that crosses the edge and reports which side was cut', () => {
		const block = clipBlock('2026-12-08T22:00:00Z', '2026-12-09T14:00:00Z', window);
		expect(block).toMatchObject({ left: 0, clippedStart: true, clippedEnd: false });
		expect(block!.width).toBeCloseTo((14 / 24) * 100, 5);
		const after = clipBlock('2026-12-09T20:00:00Z', '2026-12-10T06:00:00Z', window);
		expect(after).toMatchObject({ clippedStart: false, clippedEnd: true });
		expect(after!.left + after!.width).toBeCloseTo(100, 5);
	});

	it('drops reservations outside the window and rejects malformed times', () => {
		expect(clipBlock('2026-12-08T00:00:00Z', '2026-12-08T01:00:00Z', window)).toBeNull();
		expect(clipBlock('2026-12-11T00:00:00Z', '2026-12-11T01:00:00Z', window)).toBeNull();
		expect(clipBlock('nope', '2026-12-09T13:00:00Z', window)).toBeNull();
	});

	it('does not let a reservation that ends exactly at the window start leak in', () => {
		expect(clipBlock('2026-12-09T00:00:00Z', new Date(window.start).toISOString(), window)).toBeNull();
	});
});

describe('latest reading', () => {
	it('is null without data and never invents a zero', () => {
		expect(latestValue(undefined)).toBeNull();
		expect(latestValue([])).toBeNull();
		expect(formatPercent(null)).toBe('—');
		expect(formatPercent(latestValue([{ ts: 1, value: 41.6 }]))).toBe('42%');
	});
});


describe('fixed hour calendar', () => {
	it('keeps touch-size cells on narrow screens and fits about 24 hours on desktop', () => {
		expect([180, 520, 1056, 1164, 1644].map(timelineHourWidth)).toEqual([44, 44, 44, 48, 68]);
	});

	it('generates every elapsed hour and a local date boundary', () => {
		const hour = 3_600_000;
		const ticks = timelineTicks({ start: NOW + 123, end: NOW + 48 * hour, now: NOW, tick: hour });
		expect(ticks.length).toBe(48);
		for (let i = 1; i < ticks.length; i++) expect(ticks[i].at - ticks[i - 1].at).toBe(hour);
		expect(ticks.some((tick) => tick.major)).toBe(true);
	});
});


describe('booking history windows', () => {
	const day = 86_400_000;
	it('loads adjacent days once with stable boundaries while the viewport moves', () => {
		const anchor = NOW - 3 * day;
		const from = anchor - 2.5 * day;
		const expected = [[anchor - 4 * day, anchor - 3 * day], [anchor - 3 * day, anchor - 2 * day], [anchor - 2 * day, anchor - day], [anchor - day, anchor]];
		expect(bookingHistoryWindows(from, from + day, anchor, anchor - 117 * day)).toEqual(expected);
		expect(bookingHistoryWindows(from + 100, from + day + 100, anchor, anchor - 117 * day)).toEqual(expected);
		expect(bookingHistoryWindows(NOW, NOW + day, anchor, anchor - 117 * day)).toEqual([]);
		expect(bookingHistoryWindows(from, from + day, anchor, anchor - day)).toEqual([[anchor - day, anchor]]);
	});
});


it('filters by GPU model and count, vCPU or RAM rather than host names', () => {
	const lookup = (q: string) => matchesTimelineSpec(q, [{ model: 'NVIDIA RTX 6000 Ada', count: 2 }], 2, { vcpus: 16, ram_mb: 65536 }, [], 'en');
	for (const query of ['RTX 6000', 'GPU ２', 'vCPU 16', '64 GiB', 'RTX 16 vCPU']) expect(lookup(query)).toBe(true);
	for (const query of ['node-example', '10.0.0.1', '15 vCPU', '164 GiB']) expect(lookup(query)).toBe(false);
});

it('orders hardware by the stated priority and keeps unknown values last in both directions', () => {
	const known = { cpu: 16, memory: 96, totalVram: 24, singleVram: 12, gpus: 2 };
	const other = { ...known, cpu: 8, memory: 128 };
	expect(compareHardware(known, other, 'hardware', false)).toBeLessThan(0);
	expect(compareHardware(known, other, 'memory', false)).toBeGreaterThan(0);
	for (const ascending of [true, false]) {
		expect(compareHardware(known, { ...known, cpu: null }, 'cpu', ascending)).toBeLessThan(0);
	}
	expect(vramSortValues(2, [12, 24])).toEqual({ totalVram: 36, singleVram: 24 });
	expect(vramSortValues(2, [12, null])).toEqual({ totalVram: null, singleVram: null });
});

it('keeps the pointer time stable through fractional zoom and selects readable ticks', () => {
	const start = timelineZoomStart(1_000, 120, 0.1, 0.27);
	expect(start + 120 / 0.27).toBeCloseTo(1_000 + 120 / 0.1);
	expect(clampTimelineZoom(0)).toBe(0.2);
	expect(clampTimelineZoom(9)).toBe(6);
	expect(timelineTickSize(176)).toBe(15 * 60_000);
	expect(timelineTickSize(8.8)).toBe(6 * 3600_000);
});

describe('block widths', () => {
	const QUARTER = 900_000;
	// Desktop's narrowest hour, a wide desktop, and a sixth of a 320px and a 390px phone.
	const hourWidths = [44, 56, 320 / 6, 390 / 6];
	const zooms = [MIN_TIMELINE_ZOOM, 0.35, 0.5, 1, 2, MAX_TIMELINE_ZOOM];
	// Twelve back-to-back quarters, a gap, then one quarter alone.
	const slots = [...Array.from({ length: 12 }, (_, index) => index), 40];

	it.each(hourWidths.flatMap((hourWidth) => zooms.map((zoom) => [hourWidth, zoom] as const)))(
		'never lets dense bookings overlap (hour %f px at zoom %f)', (hourWidth, zoom) => {
			const quarter = (hourWidth * zoom) / 4;
			const blocks = slots.map((slot) => ({ left: slot * quarter, width: quarter }));
			const widths = blockWidths(blocks, []);
			blocks.slice(0, -1).forEach((block, index) => expect(block.left + widths[index]).toBeLessThanOrEqual(blocks[index + 1].left + 1e-9));
			for (let index = 0; index < 11; index += 1) expect(widths[index]).toBeCloseTo(quarter, 9);
			// Nothing follows the last one, and the gap is long enough for the one before it.
			for (const index of [11, 12]) expect(widths[index]).toBeCloseTo(Math.max(quarter, MIN_BLOCK_PX), 9);
		});

	it('widens only up to the next block or boundary, in any order of the list', () => {
		expect(blockWidths([{ left: 5, width: 2 }, { left: 0, width: 2 }], [])).toEqual([8, 5]);
		expect(blockWidths([{ left: 0, width: 2 }], [6])).toEqual([6]);
		// A boundary inside or before a block does not shorten it, and one behind it is ignored.
		expect(blockWidths([{ left: 10, width: 4 }], [3, 11])).toEqual([4]);
		expect(blockWidths([{ left: 10, width: 2 }], [3])).toEqual([8]);
		// A booking that begins right at the present has the future to widen into.
		expect(blockWidths([{ left: 10, width: 2 }], [10])).toEqual([8]);
	});

	it('keeps the exact width of bookings that start together and of long ones', () => {
		expect(blockWidths([{ left: 0, width: 2 }, { left: 0, width: 3 }], [])).toEqual([2, 3]);
		expect(blockWidths([{ left: 0, width: 100 }, { left: 100, width: 1 }], [101])).toEqual([100, 1]);
	});
});

describe('hiddenLead', () => {
	it('leaves a name in view where it is and moves a scrolled one to the visible edge', () => {
		expect(hiddenLead(100, 300, 500)).toBe(0);
		expect(hiddenLead(400, 300, 500)).toBe(100);
	});

	it('keeps room for the name at the end of a bar and never moves a tiny bar', () => {
		expect(hiddenLead(1000, 300, 500)).toBe(452);
		expect(hiddenLead(1000, 300, 20)).toBe(0);
	});
});
