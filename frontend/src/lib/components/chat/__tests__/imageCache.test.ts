import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createImageCache } from '../imageCache';
import { tileRatio } from '../galleryLayout';

let sequence = 0;
beforeEach(() => {
	sequence = 0;
	const OriginalURL = URL;
	vi.stubGlobal('URL', Object.assign(class extends OriginalURL {}, {
		createObjectURL: vi.fn(() => `blob:${++sequence}`), revokeObjectURL: vi.fn()
	}));
});
afterEach(() => vi.unstubAllGlobals());

const png = () => new Blob(['x'], { type: 'image/png' });
function deferredLoads(count: number) {
	return Array.from({ length: count }, () => {
		const gate = Promise.withResolvers<Blob>();
		return { gate, load: vi.fn((_signal: AbortSignal) => gate.promise) };
	});
}
const settle = () => new Promise((resolve) => setTimeout(resolve));

describe('image cache', () => {
	it('runs a bounded number of downloads and drops the ones nobody waits for', async () => {
		const cache = createImageCache({ concurrency: 2 });
		const loads = deferredLoads(4);
		const stop = loads.map(({ load }, index) => cache.subscribe(`k${index}`, 'image/png', load, () => {}));
		expect(loads.map(({ load }) => load.mock.calls.length)).toEqual([1, 1, 0, 0]);
		stop[2](); // queued: never starts
		stop[0](); // running: aborted, and its slot is free at once
		expect(loads[0].load.mock.calls[0][0].aborted).toBe(true);
		expect(loads.map(({ load }) => load.mock.calls.length)).toEqual([1, 1, 0, 1]);
	});

	it('downloads once per key and keeps the URL after the last tile is gone', async () => {
		const cache = createImageCache();
		const load = vi.fn(async () => png());
		const first = vi.fn();
		const stop = cache.subscribe('a', 'image/png', load, first);
		await settle();
		stop();
		const second = vi.fn();
		cache.subscribe('a', 'image/png', load, second);
		expect(load).toHaveBeenCalledTimes(1);
		expect(second).toHaveBeenCalledWith({ url: 'blob:1' });
		expect(URL.revokeObjectURL).not.toHaveBeenCalled();
		cache.clear();
		expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:1');
	});

	it('keeps bytes downloaded elsewhere without loading them again', () => {
		const cache = createImageCache();
		const load = vi.fn(async () => png());
		const listener = vi.fn();
		cache.put('a', png());
		cache.subscribe('a', 'image/png', load, listener);
		expect(listener).toHaveBeenCalledWith({ url: 'blob:1' });
		expect(load).not.toHaveBeenCalled();
	});

	it('evicts only unused entries and does not remember failures', async () => {
		const cache = createImageCache({ limit: 1 });
		cache.subscribe('a', 'image/png', async () => png(), () => {})();
		const load = vi.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValue(png());
		const listener = vi.fn();
		cache.subscribe('b', 'image/png', load, listener);
		await settle();
		expect(listener.mock.calls[0][0]).toHaveProperty('error');
		cache.subscribe('b', 'image/png', load, listener);
		await settle();
		expect(load).toHaveBeenCalledTimes(2);
		expect(cache.peek('b')).not.toBe('');
	});

	it('accepts every listed type, so a smaller copy may answer with WebP or the stored type', async () => {
		const cache = createImageCache();
		cache.subscribe('thumb:1', ['image/webp', 'image/gif'], async () => new Blob(['x'], { type: 'image/gif' }), () => {});
		cache.subscribe('thumb:2', ['image/webp', 'image/gif'], async () => png(), () => {});
		await settle();
		expect(cache.peek('thumb:1')).not.toBe('');
		expect(cache.peek('thumb:2')).toBe('');
	});

	it('reserves the stored ratio, then the requested one, then a square', () => {
		expect(tileRatio({ width: 1536, height: 1024 }, '1024x1024')).toBe(1.5);
		expect(tileRatio({ width: null, height: null }, '1024x1536')).toBeCloseTo(2 / 3);
		expect(tileRatio({}, 'auto')).toBe(1);
	});
});
