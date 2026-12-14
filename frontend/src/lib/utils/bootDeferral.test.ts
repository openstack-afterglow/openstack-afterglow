import { afterEach, describe, expect, it, vi } from 'vitest';
import { authorityReadInFlight, criticalBootPending } from './bootDeferral';

afterEach(() => { vi.useRealTimers(); authorityReadInFlight.set(false); });

describe('criticalBootPending', () => {
	it('stays synchronous when no authority read is in flight', () => {
		expect(criticalBootPending()).toBeNull();
	});

	it('holds chrome reads until the authority read settles', async () => {
		authorityReadInFlight.set(true);
		let released = false;
		void criticalBootPending()!.then(() => { released = true; });
		await Promise.resolve();
		expect(released).toBe(false);
		authorityReadInFlight.set(false);
		await new Promise((resolve) => setTimeout(resolve, 0));
		expect(released).toBe(true);
	});

	it('never waits longer than its bound for a stuck read', async () => {
		vi.useFakeTimers();
		authorityReadInFlight.set(true);
		let released = false;
		void criticalBootPending()!.then(() => { released = true; });
		await vi.advanceTimersByTimeAsync(4000);
		expect(released).toBe(true);
	});
});
