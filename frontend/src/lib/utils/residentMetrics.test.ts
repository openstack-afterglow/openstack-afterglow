import { describe, expect, it } from 'vitest';
import type { HistoryLane, HistorySeries } from '$lib/types/gpuReservation';
import {
	HISTORY_TILES, RESIDENT_GRAPHS, formatMeasure, graphMax, graphPath, historyTile, historyTilesFor, lastValue, missingReason, niceMax, residentGraph, scaleMax, stackPaths, valueAt, withSharedMemory,
} from './residentMetrics';

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const series = (values: (number | null)[], status: HistorySeries['status'] = 'available', unit = 'W'): HistorySeries => ({ unit, status, values });
const lane = (id: string, over: Partial<HistoryLane> = {}): HistoryLane => ({ resident_id: id, gpu_count: 2, gpu_models: {}, metrics: {}, gpu_metrics: {}, ...over });
const tile = (index: number, lanes: HistoryLane[], count = 4) =>
	historyTile({ start: (index * DAY) / 1000, step_s: 300, count, lanes }, index, '1d');

describe('parts of the calendar', () => {
	it('asks for what is visible first, then for the neighbours, and never for the future or for what was not kept', () => {
		const now = 100.5 * DAY;
		expect(historyTilesFor('1d', 90.2 * DAY, 91.2 * DAY, 0, now)).toEqual([91, 90, 92, 89]);
		expect(historyTilesFor('1d', 100.1 * DAY, 101.1 * DAY, 0, now)).toEqual([100, 99]);
		expect(historyTilesFor('1d', 80.4 * DAY, 80.9 * DAY, 80.5 * DAY, now)).toEqual([80, 81]);
		expect(historyTilesFor('1d', 105 * DAY, 106 * DAY, 0, now)).not.toContain(105);
	});

	it('needs about 300 values for each part and whole steps', () => {
		for (const { step, span } of Object.values(HISTORY_TILES)) {
			expect(span / 1000 / step).toBeGreaterThanOrEqual(280);
			expect(span / 1000 / step).toBeLessThanOrEqual(400);
			expect((span / 1000) % step).toBe(0);
		}
	});
});

describe('values', () => {
	const tiles = new Map([[3, tile(3, [lane('a', { metrics: { gpu_power: series([100, null, 0, 40]) }, gpu_metrics: { 1: { gpu_power: series([7, 8, 9, 9]) } } })])]]);

	it('reads the value of a moment for the machine and for one GPU, and nothing in a gap', () => {
		const at = 3 * DAY;
		expect(valueAt(tiles, 'a', 'gpu_power', at + 1)).toBe(100);
		expect(valueAt(tiles, 'a', 'gpu_power', at + 5 * 60_000)).toBeNull();
		expect(valueAt(tiles, 'a', 'gpu_power', at + 10 * 60_000)).toBe(0);
		expect(valueAt(tiles, 'a', 'gpu_power', at, 1)).toBe(7);
		expect(valueAt(tiles, 'a', 'gpu_power', at, 0)).toBeNull();
		expect(valueAt(tiles, 'a', 'gpu_power', at + 21 * 60_000)).toBeNull();
		expect(valueAt(tiles, 'b', 'gpu_power', at)).toBeNull();
		expect(lastValue(series([1, 2, null]))).toBe(2);
		expect(lastValue(series([]))).toBeNull();
	});

	it('says why nothing is drawn, and says "not provided" only when that is certain', () => {
		const part = (index: number, status: HistorySeries['status']) => tile(index, [lane('a', { metrics: { gpu_fan: series(status === 'available' ? [1] : [], status) } })]);
		expect(missingReason([part(1, 'not_provided'), part(2, 'not_provided')], 'a', 'gpu_fan')).toBe('not_provided');
		expect(missingReason([part(1, 'not_provided'), part(2, 'not_collected')], 'a', 'gpu_fan')).toBe('not_collected');
		expect(missingReason([part(1, 'not_provided'), part(2, 'available')], 'a', 'gpu_fan')).toBeNull();
		expect(missingReason([part(1, 'unavailable')], 'a', 'gpu_fan')).toBe('unavailable');
		expect(missingReason([part(1, 'available')], 'unknown', 'gpu_fan')).toBe('not_collected');
	});
});

describe('drawing', () => {
	it('interrupts the line where nothing was measured and keeps a measured zero', () => {
		const { line, area } = graphPath([50, null, 0, 100], 100, 40);
		expect(line.match(/M/g)).toHaveLength(2);
		expect(line.startsWith('M0,20.0')).toBe(true);
		expect(line).toContain('M2,40.0');
		expect(area.match(/Z/g)).toHaveLength(2);
		expect(graphPath([null, null], 100, 40)).toEqual({ line: '', area: '' });
	});

	it('gives a single value a width and stays inside of the lane', () => {
		expect(graphPath([250], 100, 40).line).toBe('M0,0.0L1,0.0');
	});

	it('uses one readable scale for GPUs and another one for whole machines', () => {
		const parts = [tile(1, [
			lane('a', { metrics: { gpu_power: series([610]) }, gpu_metrics: { 0: { gpu_power: series([320]) }, 1: { gpu_power: series([290]) } } }),
			lane('single', { gpu_count: 1, metrics: { gpu_power: series([440]) } }),
		])];
		const power = residentGraph('power');
		expect(scaleMax(parts, power, true, 'W')).toBe(500);
		expect(scaleMax(parts, power, false, 'W')).toBe(750);
		expect(scaleMax(parts, residentGraph('use'), true, '%')).toBe(100);
		expect(scaleMax([], power, true, 'W')).toBe(0);
		expect([niceMax(0, 'W'), niceMax(101, 'W'), niceMax(24 * 1024 ** 3, 'B')]).toEqual([1, 120, 24 * 1024 ** 3]);
		// A capacity is the top of its graph, and every percentage has the whole 0 to 100 scale.
		expect(graphMax(121.7 * 1024 ** 3, residentGraph('vram'), 'B')).toBe(121.7 * 1024 ** 3);
		expect(RESIDENT_GRAPHS.filter((graph) => ['use', 'cpu', 'fan', 'throttle', 'disk'].includes(graph.key)).map((graph) => ('max' in graph ? graph.max : 0))).toEqual([100, 100, 100, 100, 100]);
		expect(graphPath([90], 100, 48).line).toBe('M0,4.8L1,4.8');
	});
});

it('writes units exactly', () => {
	expect(formatMeasure(120.55, 'W', 'en')).toBe('121 W');
	expect(formatMeasure(61, '°C', 'en')).toBe('61 °C');
	expect(formatMeasure(24 * 1024 ** 3, 'B', 'en')).toBe('24 GiB');
	expect(formatMeasure(1.5 * 1024 ** 2, 'B/s', 'en')).toBe('1.5 MiB/s');
	expect(formatMeasure(0, 'B/s', 'en')).toBe('0 B/s');
	expect(formatMeasure(99.6, '%', 'en')).toBe('100%');
	expect(formatMeasure(1.256, '', 'en')).toBe('1.26');
	expect(formatMeasure(null, 'W', 'en')).toBe('—');
});

it('falls back to the first graph for a name that is no longer known', () => {
	expect(residentGraph('gone')).toBe(RESIDENT_GRAPHS[0]);
	expect(RESIDENT_GRAPHS.every((graph) => graph.metrics.length <= 2)).toBe(true);
});

describe('one memory pool shared by CPU and GPU', () => {
	const bytes = (values: (number | null)[]) => ({ unit: 'B', status: 'available' as const, values });
	const lane = withSharedMemory({
		resident_id: 'spark', gpu_count: 1, gpu_models: {}, gpu_metrics: { 0: { gpu_mem: { unit: '%', status: 'not_provided', values: [] } } }, metrics: {},
		memory_split: { gpu: bytes([80, null]), system: bytes([10, null]), total: bytes([100, 100]) },
	});

	it('shows the share of the GPU on its row and keeps unknown as null, not zero', () => {
		expect(lane.metrics.shared_free?.values).toEqual([10, null]);
		expect(lane.gpu_metrics[0]?.gpu_mem?.values).toEqual([80, null]);
		expect(lane.gpu_metrics[0]?.gpu_mem_used?.values).toEqual([80, null]);
		expect(lane.metrics.gpu_mem_total?.values).toEqual([100, 100]);
	});

	it('stacks the GPU on top of the system over the whole height', () => {
		expect(stackPaths([80, null], [10, null], [100, 100], 48)).toEqual({ system: 'M0,48.0V43.2h1V48.0Z', gpu: 'M0,43.2V4.8h1V43.2Z' });
	});
});
