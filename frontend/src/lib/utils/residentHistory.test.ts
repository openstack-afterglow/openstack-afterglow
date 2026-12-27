import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { HistoryResponse } from '$lib/types/gpuReservation';
import { ResidentHistory } from './residentHistory.svelte';

const DAY = 86_400_000;
const NOW = 20_000.5 * DAY;

interface Call { params: URLSearchParams; signal: AbortSignal; resolve: () => void; reject: () => void; tile: number }
let calls: Call[];
let history: ResidentHistory;

function answer(params: URLSearchParams): HistoryResponse {
	const metrics = Object.fromEntries(params.get('metrics')!.split(',').map((key) => [key, { unit: '%', status: 'available' as const, values: [1, null, 3] }]));
	return {
		start: Date.parse(params.get('from')!) / 1000, step_s: Number(params.get('step')), count: 3,
		lanes: [{ resident_id: 'a', gpu_count: 1, gpu_models: {}, metrics, gpu_metrics: {} }],
	};
}

beforeEach(() => {
	vi.useFakeTimers({ now: NOW });
	calls = [];
	history = new ResidentHistory((params, signal) => {
		const { promise, resolve, reject } = Promise.withResolvers<HistoryResponse>();
		calls.push({ params, signal, tile: Date.parse(params.get('from')!) / DAY, resolve: () => resolve(answer(params)), reject: () => reject(new Error('no')) });
		return promise;
	}, () => NOW - 120 * DAY);
});
afterEach(() => { history.stop(); vi.useRealTimers(); });

const flush = () => vi.advanceTimersByTimeAsync(0);
const tiles = () => calls.filter((call) => call.params.get('step') === '300').map((call) => call.tile);

describe('loading while scrolling', () => {
	it('starts when the movement settles, not for every step of it', async () => {
		history.show('1d', 'use', NOW - 0.5 * DAY, NOW + 0.5 * DAY);
		expect(tiles()).toEqual([20_000, 19_999]);
		calls.forEach((call) => call.resolve());
		await flush();
		for (let moved = 1; moved <= 50; moved += 1) history.show('1d', 'use', NOW - (0.5 + moved * 0.2) * DAY, NOW + (0.5 - moved * 0.2) * DAY);
		await vi.advanceTimersByTimeAsync(100);
		const before = calls.length;
		expect(before).toBeLessThanOrEqual(4);
		await vi.advanceTimersByTimeAsync(100);
		// Two at a time, and only where the movement ended.
		expect(calls.length - before).toBeLessThanOrEqual(2);
		expect(tiles().slice(before).every((tile) => tile >= 19_988 && tile <= 19_991)).toBe(true);
	});

	it('cancels what is no longer wanted and ignores its answer', async () => {
		history.show('1d', 'use', NOW - 30 * DAY, NOW - 29 * DAY);
		const [first] = calls;
		history.show('1d', 'use', NOW - 60 * DAY, NOW - 59 * DAY);
		await vi.advanceTimersByTimeAsync(200);
		expect(first.signal.aborted).toBe(true);
		first.resolve();
		await flush();
		expect(history.tiles.size).toBe(0);
		expect(history.failed).toBe(false);
	});

	it('shows what was loaded before without asking again, also after another graph', async () => {
		const settle = async () => { for (let round = 0; round < 5; round += 1) { calls.forEach((call) => call.resolve()); await vi.advanceTimersByTimeAsync(200); } };
		history.show('1d', 'use', NOW - 30.4 * DAY, NOW - 29.6 * DAY);
		await settle();
		const loaded = history.tiles.size;
		expect(loaded).toBe(3);
		history.show('1d', 'power', NOW - 30.4 * DAY, NOW - 29.6 * DAY);
		expect(history.tiles.size).toBe(0);
		await settle();
		expect(calls.some((call) => call.params.get('metrics') === 'gpu_power,gpu_power_limit,cpu,memory')).toBe(true);
		const asked = calls.length;
		history.show('1d', 'use', NOW - 30.4 * DAY, NOW - 29.6 * DAY);
		expect(history.tiles.size).toBe(loaded);
		await vi.advanceTimersByTimeAsync(500);
		expect(calls.slice(asked).filter((call) => call.params.get('step') === '300')).toHaveLength(0);
	});

	it('renews only the running part on a refresh and keeps the old one until then', async () => {
		history.show('1d', 'use', NOW - 0.9 * DAY, NOW + 0.1 * DAY);
		calls.forEach((call) => call.resolve());
		await vi.advanceTimersByTimeAsync(200);
		calls.forEach((call) => call.resolve());
		await flush();
		const shown = history.tiles;
		const asked = calls.length;
		await vi.advanceTimersByTimeAsync(60_000);
		history.refresh();
		const renewed = calls.slice(asked).filter((call) => call.params.get('step') === '300').map((call) => call.tile);
		expect(renewed).toContain(20_000);
		expect(renewed).not.toContain(19_998);
		expect(history.tiles).toBe(shown);
	});

	it('does not repeat a failed request until the next refresh', async () => {
		history.show('1d', 'use', NOW - 0.4 * DAY, NOW + 0.1 * DAY);
		calls.forEach((call) => call.reject());
		await vi.advanceTimersByTimeAsync(5000);
		const asked = calls.length;
		expect(asked).toBeLessThanOrEqual(3);
		expect(history.failed).toBe(true);
		await vi.advanceTimersByTimeAsync(60_000);
		expect(calls).toHaveLength(asked);
		history.refresh();
		expect(calls.length).toBeGreaterThan(asked);
	});

	it('forgets everything for another project', async () => {
		history.show('1d', 'use', NOW - 0.4 * DAY, NOW);
		history.refresh();
		const running = [...calls];
		history.reset();
		expect(running.every((call) => call.signal.aborted)).toBe(true);
		running.forEach((call) => call.resolve());
		await flush();
		expect([history.tiles.size, history.readings.size, history.readAt]).toEqual([0, 0, null]);
	});
});

it('reads the latest values of the usual metrics and of the chosen graph', async () => {
	history.show('1w', 'power', NOW - DAY, NOW);
	calls.length = 0;
	history.refresh();
	calls.filter((call) => call.params.get('step') === '120').forEach((call) => call.resolve());
	await flush();
	expect(Object.keys(history.readings.get('a')!.metrics).sort()).toEqual(['cpu', 'gpu_mem', 'gpu_mem_total', 'gpu_power', 'gpu_power_limit', 'gpu_util', 'memory']);
	expect(history.readAt).toBeLessThanOrEqual(NOW);
});
