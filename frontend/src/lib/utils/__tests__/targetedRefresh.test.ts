import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import TargetedRefreshWrapper from './_TargetedRefreshWrapper.svelte';

const stable = { id: 'stable', transitioning: false };
const busy = { id: 'busy', transitioning: true };

beforeEach(() => {
	vi.useFakeTimers();
	vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
	vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true);
	localStorage.removeItem('autoRefresh.targeted-test-list.active');
	localStorage.removeItem('autoRefresh.targeted-test-list.interval');
});
afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
	vi.useRealTimers();
});

describe('targeted resource refresh', () => {
	it('observes only the transitional item at 4s and leaves the 10s list cadence intact after settlement', async () => {
		const read = vi.fn(async () => 'available');
		const apply = vi.fn();
		const refresh = vi.fn();
		const view = render(TargetedRefreshWrapper, { scope: 'project-a', rows: [stable, busy], read, apply, refresh });
		await vi.advanceTimersByTimeAsync(3_999);
		expect(read).not.toHaveBeenCalled();
		await vi.advanceTimersByTimeAsync(1);
		expect(read.mock.calls).toHaveLength(1);
		expect(read).toHaveBeenCalledWith(busy.id, expect.any(AbortSignal));
		expect(apply).toHaveBeenCalledExactlyOnceWith(busy.id, 'available');
		expect(refresh).not.toHaveBeenCalled();
		await view.rerender({ rows: [stable, { ...busy, transitioning: false }] });
		await vi.advanceTimersByTimeAsync(6_000);
		expect(read).toHaveBeenCalledOnce();
		expect(refresh).toHaveBeenCalledOnce();
	});

	it('aborts a stale owner round and rejects its late result even when the same ID is visible', async () => {
		const old = Promise.withResolvers<string>();
		const read = vi.fn<(id: string, signal: AbortSignal) => Promise<string>>()
			.mockReturnValueOnce(old.promise).mockResolvedValue('new-owner');
		const apply = vi.fn();
		const view = render(TargetedRefreshWrapper, { scope: 'project-a', rows: [busy], read, apply, refresh: vi.fn() });
		await vi.advanceTimersByTimeAsync(4_000);
		await view.rerender({ scope: 'project-b' });
		expect(read.mock.calls[0][1].aborted).toBe(true);
		old.resolve('stale');
		await vi.advanceTimersByTimeAsync(4_000);
		expect(apply).toHaveBeenCalledExactlyOnceWith(busy.id, 'new-owner');
	});

	it('resumes with undispatched IDs when the 10s list refresh supersedes a slow round', async () => {
		const rows = Array.from({ length: 30 }, (_, index) => ({ id: String(index), transitioning: true }));
		const ids = rows.map(row => row.id);
		const read = vi.fn<(_id: string, _signal: AbortSignal) => Promise<string>>(() => {
			const { promise, resolve } = Promise.withResolvers<string>();
			window.setTimeout(() => resolve('available'), 1_501);
			return promise;
		});
		const apply = vi.fn();
		const refresh = vi.fn<() => void | Promise<void>>();
		const view = render(TargetedRefreshWrapper, { scope: 'project-a:1', rows, read, apply, refresh });
		refresh.mockImplementationOnce(() => view.rerender({ scope: 'project-a:2' }));
		const dispatched = () => read.mock.calls.map(([id]) => id);

		await vi.advanceTimersByTimeAsync(9_999);
		expect(refresh).not.toHaveBeenCalled();
		expect(dispatched()).toEqual(ids.slice(0, 16));
		await vi.advanceTimersByTimeAsync(1);
		expect(refresh).toHaveBeenCalledOnce();
		expect(read.mock.calls[0][1].aborted).toBe(true);

		await vi.advanceTimersByTimeAsync(3_999);
		expect(read).toHaveBeenCalledTimes(16);
		expect(apply).toHaveBeenCalledTimes(12);
		await vi.advanceTimersByTimeAsync(1);
		expect(dispatched().slice(16)).toEqual(ids.slice(16, 20));
		await vi.advanceTimersByTimeAsync(6_004);
		expect(dispatched().slice(28, 34)).toEqual([...ids.slice(28), ...ids.slice(0, 4)]);
		expect(apply).toHaveBeenCalledWith('29', 'available');
	});

	it('waits for a slow round, bounds concurrency, and stops on Off', async () => {
		const pending = Promise.withResolvers<string>();
		const read = vi.fn<(id: string, signal: AbortSignal) => Promise<string>>().mockReturnValue(pending.promise);
		const apply = vi.fn();
		const rows = Array.from({ length: 7 }, (_, index) => ({ id: String(index), transitioning: true }));
		render(TargetedRefreshWrapper, { scope: 'project-a', rows, read, apply, refresh: vi.fn() });
		await vi.advanceTimersByTimeAsync(9_000);
		expect(read).toHaveBeenCalledTimes(4);
		await fireEvent.click(screen.getByRole('button', { name: 'Automatic refresh' }));
		expect(read.mock.calls.every(([, signal]) => signal.aborted)).toBe(true);
		pending.resolve('available');
		await vi.advanceTimersByTimeAsync(10_000);
		expect(read).toHaveBeenCalledTimes(4);
		expect(apply).not.toHaveBeenCalled();
	});

	it('defers individual network reads until the page is visible and online', async () => {
		const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
		const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
		const read = vi.fn(async () => 'available');
		render(TargetedRefreshWrapper, { scope: 'project-a', rows: [busy], read, apply: vi.fn(), refresh: vi.fn() });
		await vi.advanceTimersByTimeAsync(8_000);
		expect(read).not.toHaveBeenCalled();
		hidden.mockReturnValue(false);
		document.dispatchEvent(new Event('visibilitychange'));
		await vi.advanceTimersByTimeAsync(4_000);
		expect(read).not.toHaveBeenCalled();
		online.mockReturnValue(true);
		window.dispatchEvent(new Event('online'));
		await vi.advanceTimersByTimeAsync(4_000);
		expect(read).toHaveBeenCalledOnce();
	});
});
