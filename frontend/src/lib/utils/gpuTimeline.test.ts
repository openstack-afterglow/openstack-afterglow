import { describe, expect, it } from 'vitest';
import { clipBlock, formatPercent, latestValue, mergeResidentMetrics, sparkline, timelineTicks, timelineWindow } from './gpuTimeline';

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

describe('sparkline', () => {
	const window = timelineWindow('1d', NOW);
	const at = (hours: number) => (NOW + hours * 3600_000) / 1000;

	it('never connects samples across a data gap', () => {
		const result = sparkline(
			[
				{ ts: at(-3), value: 10 },
				{ ts: at(-3) + 60, value: 20 },
				{ ts: at(-1), value: 90 },
				{ ts: at(-1) + 60, value: 80 },
			],
			window,
			240,
			40,
		);
		expect(result.line).toHaveLength(2);
		expect(result.area).toHaveLength(2);
	});

	it('clamps out-of-range values and skips non-finite and out-of-window samples', () => {
		const result = sparkline(
			[
				{ ts: at(-30), value: 50 },
				{ ts: at(-2), value: 250 },
				{ ts: at(-2) + 60, value: Number.NaN },
				{ ts: at(-2) + 120, value: -5 },
			],
			window,
			240,
			40,
		);
		expect(result.line).toHaveLength(1);
		const ys = [...result.line[0].matchAll(/,(-?\d+\.\d)/g)].map((match) => Number(match[1]));
		expect(Math.min(...ys)).toBe(0);
		expect(Math.max(...ys)).toBe(40);
	});

	it('gives a single sample visible width', () => {
		const result = sparkline([{ ts: at(-1), value: 40 }], window, 240, 40);
		expect(result.line[0].split('L')).toHaveLength(2);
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

it('merges split history by resident, GPU index and metric without filling gaps', () => {
	const resident = { resident_id: 'one', name: 'lab', status: 'ready', gpu_count: 3, gpu_profile: 'H100', metrics: {} };
	const missing = { status: 'unavailable', unit: '%', series: [] };
	const metric = (ts: number, value: number) => ({ status: 'available', unit: '%', series: [{ ts, value }] });
	const merged = mergeResidentMetrics(
		[{ ...resident, gpu_metrics: { 0: { gpu_util: metric(100, 42) }, 2: { gpu_mem: metric(100, 30) } } }],
		[{ ...resident, gpu_metrics: { 0: { gpu_util: metric(300, 0) }, 1: { gpu_util: missing }, 2: { gpu_mem: missing } } }],
	);
	expect(merged[0].gpu_metrics).toEqual({
		0: { gpu_util: { status: 'available', unit: '%', series: [{ ts: 100, value: 42 }, { ts: 300, value: 0 }] } },
		1: { gpu_util: missing },
		2: { gpu_mem: metric(100, 30) },
	});
});
