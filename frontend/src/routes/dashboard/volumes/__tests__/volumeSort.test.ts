import { filterRows } from '$lib/components/ui/__tests__/filterRows';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import type { Volume } from '$lib/types/volume';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { t } from '$lib/i18n/ns/volume';
import { t as commonT } from '$lib/i18n/ns/common';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn(), prefetch: vi.fn(), normalRefresh: vi.fn(), active: false }));
vi.mock('$lib/api/client', () => {
	class ApiError extends Error { constructor(public status: number, message: string) { super(message); } }
	return { api: mocks, ApiError };
});
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'token', userId: 'user-a', projectId: 'project-a', canWrite: true, isSystemAdmin: false }),
	canWrite: writable(true), projectSwitching: writable(false),
	authReady: writable(true), getAuthVerificationEpoch: () => 1,
}));
vi.mock('$lib/utils/autoRefresh.svelte', () => ({
	createAutoRefresh: (refresh: (force?: boolean) => void) => {
		mocks.normalRefresh.mockImplementation(() => refresh());
		return { active: mocks.active, intervalSeconds: 15, intervalOptions: [10, 15, 30, 60], refresh: () => refresh(true) };
	},
}));
vi.mock('$lib/stores/betaFeatures', () => ({ betaFeatures: writable({ volumeSnapshots: true }) }));

import { ApiError } from '$lib/api/client';

import Page from '../+page.svelte';

let inventory: Volume[];
const makeVolume = (id: string, name: string, created_at: string | null): Volume => ({ id, name, created_at, status: 'available', size: 20, volume_type: 'ssd', attachments: [] });
const namesInPanel = () => within(document.getElementById('volume-resource-panel')!).getAllByText(/^(Alpha|Bravo|Charlie|Delta)$/).map(element => element.textContent);

beforeAll(() => {
	Element.prototype.animate = vi.fn().mockReturnValue({ finished: Promise.resolve(), cancel: vi.fn(), play: vi.fn() });
	window.matchMedia ??= ((query: string) => ({ matches: false, media: query, onchange: null, addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false })) as unknown as typeof window.matchMedia;
});
beforeEach(() => {
	vi.clearAllMocks();
	mocks.active = false;
	initLocale('ko');
	inventory = [makeVolume('vol-b', 'Bravo', '2026-10-01T00:00:00Z'), makeVolume('vol-a', 'Alpha', '2026-10-03T00:00:00Z'), makeVolume('vol-c', 'Charlie', null)];
	mocks.get.mockImplementation((path: string) => {
		if (path === '/api/v1/volumes') return Promise.resolve([...inventory]);
		if (path === '/api/v1/dashboard/quotas') return Promise.resolve({ storage: { volumes: { limit: 10, in_use: inventory.length }, gigabytes: { limit: 1000, in_use: inventory.length * 20 } } });
		return Promise.resolve([]);
	});
});
afterEach(() => {
	cleanup();
	vi.useRealTimers();
	vi.restoreAllMocks();
});

describe('project volume list sorting', () => {
	it('cycles column ordering without mutating inventory and retains sorting through refresh and snapshot tabs', async () => {
		render(Page);
		await screen.findByText('Alpha');
		const nameSort = (direction: 'none' | 'ascending' | 'descending') => screen.getByRole('button', { name: commonT('table.sortColumn', { column: t('listTable.name'), direction: commonT(`table.${direction}`) }) });
		expect(namesInPanel()).toEqual(['Alpha', 'Bravo', 'Charlie']);
		await fireEvent.click(screen.getByRole('checkbox', { name: 'Alpha 선택' }));
		for (const [direction, expected] of [
			['none', ['Alpha', 'Bravo', 'Charlie']],
			['ascending', ['Charlie', 'Bravo', 'Alpha']],
			['descending', ['Alpha', 'Bravo', 'Charlie']],
		] as const) {
			await fireEvent.click(nameSort(direction));
			expect(namesInPanel()).toEqual(expected);
			expect((screen.getByRole('checkbox', { name: 'Alpha 선택' }) as HTMLInputElement).checked).toBe(false);
			expect((screen.getByRole('checkbox', { name: 'Bravo 선택' }) as HTMLInputElement).checked).toBe(false);
			expect((screen.getByRole('checkbox', { name: 'Charlie 선택' }) as HTMLInputElement).checked).toBe(false);
		}
		expect(inventory.map(volume => volume.id)).toEqual(['vol-b', 'vol-a', 'vol-c']);
		expect(mocks.get.mock.calls.filter(([path]) => path === '/api/v1/volumes')).toHaveLength(1);
		await fireEvent.click(nameSort('none'));
		await fireEvent.click(nameSort('ascending'));
		inventory = [...inventory, makeVolume('vol-d', 'Delta', '2026-10-04T00:00:00Z')];
		await fireEvent.click(screen.getByRole('button', { name: commonT('autoRefresh.refreshNow') }));
		await waitFor(() => expect(namesInPanel()).toEqual(['Delta', 'Charlie', 'Bravo', 'Alpha']));
		expect(nameSort('descending')).toBeTruthy();
		expect(mocks.get).toHaveBeenCalledWith('/api/v1/volumes', 'token', 'project-a', { refresh: true });
		await fireEvent.click(screen.getByRole('tab', { name: /스냅샷/ }));
		await fireEvent.click(screen.getByRole('tab', { name: /볼륨/ }));
		expect(nameSort('descending')).toBeTruthy();
		expect(namesInPanel()).toEqual(['Delta', 'Charlie', 'Bravo', 'Alpha']);
	});

	it('filters the complete project inventory and paginates only the matching projection', async () => {
		inventory = Array.from({ length: 25 }, (_, index) => makeVolume(`vol-${String(index).padStart(2, '0')}`, `Dataset ${index}`, null));
		const view = render(Page);
		await screen.findByRole('button', { name: 'Dataset 0' });
		expect(screen.queryByRole('button', { name: 'Dataset 24' })).toBeNull();
		await filterRows('^Dataset 24$');
		expect(screen.getByRole('button', { name: 'Dataset 24' })).toBeTruthy();
		expect(screen.queryByRole('button', { name: 'Dataset 0' })).toBeNull();
		expect(screen.getByTestId('project-volume-footer').textContent).toContain(t('page.resultCount', { filtered: 1, total: 25 }));
		expect(mocks.get.mock.calls.filter(([path]) => path === '/api/v1/volumes')).toHaveLength(1);
		expect(mocks.post).not.toHaveBeenCalled();
	});

	it('polls only visible transitions and keeps the row after a transient read failure', async () => {
		mocks.active = true;
		vi.useFakeTimers();
		vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
		inventory = Array.from({ length: 21 }, (_, index) => makeVolume(
			`vol-${String(index).padStart(2, '0')}`, `Dataset ${index}`, null,
		));
		inventory[0].status = 'extending';
		inventory[1].status = 'awaiting-transfer';
		inventory[20].status = 'creating';
		const existingGet = mocks.get.getMockImplementation()!;
		const read = vi.fn()
			.mockRejectedValueOnce(new ApiError(503, 'Unavailable'))
			.mockResolvedValueOnce({ ...inventory[0], status: 'available', name: 'Extended disk', size: 40 });
		mocks.get.mockImplementation((path: string) => path.startsWith('/api/v1/volumes/vol-') ? read() : existingGet(path));

		render(Page);
		await vi.advanceTimersByTimeAsync(3999);
		expect(read).not.toHaveBeenCalled();
		await vi.advanceTimersByTimeAsync(1);
		expect(mocks.get).toHaveBeenCalledWith('/api/v1/volumes/vol-00', 'token', 'project-a', {
			cache: 'no-store', signal: expect.any(AbortSignal),
		});
		expect(screen.getByRole('button', { name: 'Dataset 0' })).toBeTruthy();
		await vi.advanceTimersByTimeAsync(4000);
		expect(screen.getByRole('button', { name: 'Extended disk' })).toBeTruthy();
		await vi.advanceTimersByTimeAsync(8000);
		expect(read).toHaveBeenCalledTimes(2);
		expect(mocks.get.mock.calls.filter(([path]) => path === '/api/v1/volumes')).toHaveLength(1);
		expect(mocks.get.mock.calls.filter(([path]) => path === '/api/v1/volume-snapshots')).toHaveLength(1);

		inventory[0] = { ...inventory[0], status: 'available', name: 'Extended disk', size: 40 };
		await mocks.normalRefresh();
		expect(mocks.get).toHaveBeenLastCalledWith('/api/v1/dashboard/quotas', 'token', 'project-a', undefined);
		const listCalls = () => mocks.get.mock.calls.filter(([path]) => path === '/api/v1/volumes');
		expect(listCalls().at(-1)?.[3]).toMatchObject({ refresh: true });
		// A tick during an active list read skips only that reader. Once it settles,
		// the following automatic list read must not carry the old cache bypass.
		await vi.advanceTimersByTimeAsync(0);
		mocks.normalRefresh();
		expect(listCalls()).toHaveLength(3);
		expect(listCalls().at(-1)?.[3]).toBeUndefined();
	});

	it('shows a settled quota and snapshot inventory before a delayed volume list', async () => {
		const pending = Promise.withResolvers<Volume[]>();
		const previous = mocks.get.getMockImplementation()!;
		mocks.get.mockImplementation((path: string) => {
			if (path === '/api/v1/volumes') return pending.promise;
			if (path === '/api/v1/volume-snapshots') return Promise.resolve([
				{ id: 'saved', name: 'Recovered disk', volume_id: 'vol-a', size: 20, status: 'available', created_at: null },
			]);
			return previous(path);
		});
		render(Page);
		expect(await screen.findByText('1,000')).toBeTruthy();
		await fireEvent.click(screen.getByRole('tab', { name: /스냅샷/ }));
		expect(await screen.findByText('Recovered disk')).toBeTruthy();
		pending.resolve(inventory);
	});

	it('does not present snapshot or quota failures as successful empty observations', async () => {
		mocks.get.mockImplementation((path: string) => {
			if (path === '/api/v1/volumes') return Promise.resolve([]);
			if (path === '/api/v1/volume-snapshots' || path === '/api/v1/dashboard/quotas') return Promise.reject(new Error('provider unavailable'));
			return Promise.resolve([]);
		});
		render(Page);
		expect(await screen.findByText(t('page.quotasUnavailable'))).toBeTruthy();
		await fireEvent.click(screen.getByRole('tab', { name: t('tabs.snapshotsUnknown') }));
		expect(await screen.findByText(t('page.snapshotsUnavailable'))).toBeTruthy();
		expect(screen.queryByText(t('snapshotListTable.empty'))).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: commonT('actionMenu.more') }));
		expect(screen.getByRole('button', { name: t('transferModal.receiveTitle') })).toBeTruthy();
		expect(screen.getByRole('button', { name: t('transferModal.listTitle') })).toBeTruthy();
		expect(mocks.post).not.toHaveBeenCalled();
	});
});
