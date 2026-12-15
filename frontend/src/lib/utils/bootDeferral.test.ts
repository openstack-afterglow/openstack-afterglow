import { afterEach, describe, expect, it, vi } from 'vitest';
import { authorityReadInFlight, beginBootGate, criticalBootActive, criticalBootPending, settleBootGate } from './bootDeferral';

afterEach(() => { vi.useRealTimers(); authorityReadInFlight.set(false); settleBootGate(); });
// Releases run through a queued microtask and then the awaiting callback.
const microtasks = async () => { for (let i = 0; i < 4; i++) await Promise.resolve(); };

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

	it('holds chrome reads from page boot until the first authority read settles, before that read starts', async () => {
		beginBootGate();
		expect(criticalBootActive()).toBe(true);
		let released = false;
		void criticalBootPending()!.then(() => { released = true; });
		// The permission read starts and finishes; only its settlement releases the gate.
		authorityReadInFlight.set(true);
		authorityReadInFlight.set(false);
		await microtasks();
		expect(released).toBe(false);
		settleBootGate();
		await microtasks();
		expect(released).toBe(true);
		expect(criticalBootActive()).toBe(false);
	});

	it('closes the page boot gate on its own when no authority read ever settles', async () => {
		vi.useFakeTimers();
		beginBootGate();
		let released = false;
		void criticalBootPending()!.then(() => { released = true; });
		await vi.advanceTimersByTimeAsync(3999);
		expect(released).toBe(false);
		await vi.advanceTimersByTimeAsync(1);
		expect(released).toBe(true);
		expect(criticalBootActive()).toBe(false);
	});
});
