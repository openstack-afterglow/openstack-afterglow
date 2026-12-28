import { describe, expect, it } from 'vitest';
import { readServerClock, sampleServerClock } from './gpuServerClock';

const server_time = '2026-12-28T05:45:00.125Z';
const payload = { server_time, timezone: 'UTC' } as const;
const epoch = Date.parse(server_time);

describe('HPC server clock', () => {
	it('advances the API timestamp with monotonic elapsed time and half the request latency', () => {
		const sample = sampleServerClock(payload, 100, 300)!;
		expect(readServerClock(sample, 1_300, epoch + 1_100)).toEqual({ serverMs: epoch + 1_100, skewed: false });
	});

	it('warns in either direction only when the discrepancy exceeds five seconds', () => {
		const sample = sampleServerClock(payload, 0, 0)!;
		for (const offset of [-5_001, 5_001]) expect(readServerClock(sample, 0, epoch + offset).skewed).toBe(true);
		for (const offset of [-5_000, 5_000]) expect(readServerClock(sample, 0, epoch + offset).skewed).toBe(false);
	});

	it('does not invent a time when the read is invalid or too slow', () => {
		expect(sampleServerClock({ ...payload, server_time: 'invalid' }, 100, 300)).toBeNull();
		expect(sampleServerClock(payload, 100, 4_101)).toBeNull();
	});
});
