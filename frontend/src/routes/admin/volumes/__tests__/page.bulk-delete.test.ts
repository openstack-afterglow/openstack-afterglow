import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import { tick } from 'svelte';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	post: vi.fn(),
	prefetch: vi.fn(),
	confirm: vi.fn(),
	success: vi.fn(),
	error: vi.fn(),
}));

vi.mock('$lib/api/client', () => ({
	api: { get: mocks.get, post: mocks.post, prefetch: mocks.prefetch },
	ApiError: class ApiError extends Error {},
}));
vi.mock('$lib/stores/auth', () => ({ auth: writable({ token: 'token', projectId: 'project' }), authReady: writable(true), projectSwitching: writable(false) }));
vi.mock('$lib/stores/projectNames', async () => {
	const names = writable(new Map<string, string>());
	return { projectNames: Object.assign(names, { load: vi.fn().mockResolvedValue(new Map<string, string>()) }) };
});
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog: mocks.confirm }));
vi.mock('$lib/stores/toast', () => ({ toast: { success: mocks.success, error: mocks.error } }));
vi.mock('$lib/utils/autoRefresh.svelte', () => ({
	createAutoRefresh: () => ({ active: false, intervalSeconds: 30, intervalOptions: [15, 30, 60] }),
}));

import Page from '../+page.svelte';

const firstVolume = { id: 'vol-1', name: 'first-volume', status: 'available', size: 10, project_id: 'project', project_name: 'Project', domain_id: 'domain', domain_name: 'Domain', owner_status: 'known' as const, volume_type: 'fast', created_at: '2026-09-01' };
const secondVolume = { ...firstVolume, id: 'vol-2', name: 'second-volume', status: 'in-use', size: 20, created_at: '2026-09-02' };

function setupGet(listResponses: Array<{ items: typeof firstVolume[]; next_marker: string | null }>, summaries: Array<{ total: number; statuses: { status: string; count: number }[] }>) {
	mocks.get.mockImplementation((path: string) => {
		if (path.startsWith('/api/v1/admin/all-volumes')) return Promise.resolve(listResponses.shift() ?? { items: [], next_marker: null });
		if (path.startsWith('/api/v1/admin/volumes/status-summary')) {
			const summary = summaries.shift() ?? { total: 0, statuses: [] };
			const attached = summary.statuses.find(row => row.status === 'in-use')?.count ?? 0;
			const available = summary.statuses.find(row => row.status === 'available')?.count ?? 0;
			return Promise.resolve({ ...summary, total_gb: summary.total * 10, attached_count: attached, attached_gb: attached * 10, available_count: available, available_gb: available * 10, domains: [], filtered_total: summary.total, filtered_gb: summary.total * 10 });
		}
		if (path.startsWith('/api/v1/admin/timeseries/volumes')) return Promise.resolve([]);
		return Promise.resolve([]);
	});
}

describe('admin volume bulk deletion', () => {
	beforeEach(() => {
		vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() })));
		mocks.get.mockReset();
		mocks.post.mockReset();
		mocks.prefetch.mockReset().mockResolvedValue(undefined);
		mocks.confirm.mockReset().mockResolvedValue(true);
		mocks.success.mockReset();
		mocks.error.mockReset();
	});

	afterEach(() => vi.unstubAllGlobals());

	it('removes successful selections and retains failed volumes after a confirmed request', async () => {
		setupGet(
			[{ items: [firstVolume, secondVolume], next_marker: null }, { items: [secondVolume], next_marker: null }],
			[{ total: 2, statuses: [{ status: 'available', count: 1 }, { status: 'in-use', count: 1 }] }, { total: 1, statuses: [{ status: 'in-use', count: 1 }] }],
		);
		mocks.post.mockResolvedValue({
			results: [
				{ id: 'vol-1', ok: true, error: null },
				{ id: 'vol-2', ok: false, error: 'attached' },
			],
		});

		render(Page);
		await fireEvent.click(await screen.findByRole('checkbox', { name: 'first-volume 선택' }));
		await fireEvent.click(screen.getByRole('checkbox', { name: 'second-volume 선택' }));
		const overlay = screen.getByRole('region', { name: '선택한 관리자 볼륨 일괄 작업' });
		await fireEvent.click(within(overlay).getByRole('button', { name: '삭제' }));

		await vi.waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
			'/api/v1/admin/volumes/bulk-delete',
			{ volume_ids: ['vol-1', 'vol-2'] },
			'token',
			'project',
		));
		await vi.waitFor(() => expect(screen.queryByRole('checkbox', { name: 'first-volume 선택' })).toBeNull());
		expect((screen.getByRole('checkbox', { name: 'second-volume 선택' }) as HTMLInputElement).checked).toBe(true);
	});


	it('does not offer stale-row selection while a replacement boundary loads', async () => {
		setupGet([{ items: [firstVolume], next_marker: 'vol-1' }], [{ total: 2, statuses: [{ status: 'available', count: 2 }] }]);
		render(Page);
		await screen.findByRole('checkbox', { name: 'first-volume 선택' });
		const replacement = Promise.withResolvers<{ items: typeof firstVolume[]; next_marker: null }>();
		mocks.get.mockReturnValueOnce(replacement.promise);
		await fireEvent.click(screen.getByRole('button', { name: '다음 →' }));
		expect(screen.queryByRole('checkbox', { name: 'first-volume 선택' })).toBeNull();
		expect(screen.queryByRole('region', { name: '선택한 관리자 볼륨 일괄 작업' })).toBeNull();
		replacement.resolve({ items: [secondVolume], next_marker: null });
		await screen.findByRole('checkbox', { name: 'second-volume 선택' });
	});

	it('does not submit a confirmation accepted after its result boundary changes', async () => {
		setupGet([{ items: [firstVolume], next_marker: 'vol-1' }, { items: [secondVolume], next_marker: null }], [{ total: 2, statuses: [{ status: 'available', count: 1 }, { status: 'in-use', count: 1 }] }]);
		const confirmation = Promise.withResolvers<boolean>();
		mocks.confirm.mockReturnValueOnce(confirmation.promise);
		render(Page);
		await fireEvent.click(await screen.findByRole('checkbox', { name: 'first-volume 선택' }));
		await fireEvent.click(within(screen.getByRole('region', { name: '선택한 관리자 볼륨 일괄 작업' })).getByRole('button', { name: '삭제' }));
		await fireEvent.click(screen.getByRole('button', { name: '다음 →' }));
		await screen.findByRole('checkbox', { name: 'second-volume 선택' });
		confirmation.resolve(true);
		await tick();
		expect(mocks.post).not.toHaveBeenCalled();
	});

	it('keeps native bulk failure semantics and offers detail diagnostics for failed creation-stage volumes', async () => {
		const creating = { ...secondVolume, status: 'creating' };
		setupGet(
			[{ items: [firstVolume, creating], next_marker: null }, { items: [creating], next_marker: null }],
			[{ total: 2, statuses: [{ status: 'available', count: 1 }, { status: 'creating', count: 1 }] }, { total: 1, statuses: [{ status: 'creating', count: 1 }] }],
		);
		const get = mocks.get.getMockImplementation()!;
		mocks.get.mockImplementation((path: string) => {
			if (path === '/api/v1/admin/volumes/vol-2') return Promise.resolve({
				...creating, attachments: [], metadata: {}, description: '', bootable: false, encrypted: false, multiattach: false,
			});
			if (path === '/api/v1/admin/volumes/vol-2/delete-diagnostics') return Promise.reject(new Error('unavailable'));
			return get(path);
		});
		mocks.post.mockResolvedValue({ results: [
			{ id: firstVolume.id, ok: true, error: null },
			{ id: creating.id, ok: false, error: 'Volume status must be available or error' },
		] });
		render(Page);
		await fireEvent.click(await screen.findByRole('checkbox', { name: 'first-volume 선택' }));
		await fireEvent.click(screen.getByRole('checkbox', { name: 'second-volume 선택' }));
		await fireEvent.click(within(screen.getByRole('region', { name: '선택한 관리자 볼륨 일괄 작업' })).getByRole('button', { name: '삭제' }));
		const diagnose = await screen.findByRole('button', { name: '상세 진단 열기: second-volume' });
		expect((await screen.findByRole('checkbox', { name: 'second-volume 선택' }) as HTMLInputElement).checked).toBe(true);
		await fireEvent.click(diagnose);
		await vi.waitFor(() => expect(mocks.get.mock.calls.some(([path]) => path === '/api/v1/admin/volumes/vol-2/delete-diagnostics')).toBe(true), { timeout: 5000 });
		expect(mocks.post).toHaveBeenCalledOnce();
	});
});
