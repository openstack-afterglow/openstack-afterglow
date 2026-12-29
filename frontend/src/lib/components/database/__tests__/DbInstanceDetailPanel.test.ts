import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, tick } from 'svelte';
import { ApiError } from '$lib/api/client';
import type * as ClientModule from '$lib/api/client';
import { t } from '$lib/i18n/ns/database';
import DbInstanceDetailPanel from '../DbInstanceDetailPanel.svelte';
import { t as common } from '$lib/i18n/ns/common';

const transport = vi.hoisted(() => ({ get: vi.fn(), autoRefresh: false }));
vi.mock('$lib/api/client', async (importOriginal) => {
	const actual = await importOriginal<typeof ClientModule>();
	return { ...actual, api: { get: transport.get, withExperience() { return this; } } };
});
vi.mock('$lib/utils/autoRefresh.svelte', () => ({
	createAutoRefresh: () => ({ active: transport.autoRefresh, intervalSeconds: 15, intervalOptions: [10, 15, 30, 60] }),
}));
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog: vi.fn() }));
vi.mock('$lib/stores/toast', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

beforeEach(() => { vi.clearAllMocks(); });
afterEach(() => {
	cleanup();
	transport.autoRefresh = false;
	vi.useRealTimers();
	vi.restoreAllMocks();
});

function serveEmptyCatalog(status: number) {
	const reads = new Map<string, number>();
	transport.get.mockImplementation((path: string, token?: string, project?: string) => {
		const key = JSON.stringify([path, token, project]);
		const count = (reads.get(key) ?? 0) + 1;
		reads.set(key, count);
		// Bound the failing-before effect: an unintended repeat cannot create an endless test loop.
		if (count > 1) return new Promise(() => {});
		if (/\/database-instances\/db-[ab]$/.test(path)) {
			return Promise.reject(new ApiError(status, 'PRIVATE-UPSTREAM-DETAIL'));
		}
		return Promise.resolve([]);
	});
	return reads;
}

async function settleAssignments() {
	await tick();
	flushSync();
	await tick();
}

describe('database detail read lifecycle', () => {
	it('reads only the transitioning instance, passing no-store and stopping when it disappears', async () => {
		vi.useFakeTimers();
		vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
		transport.autoRefresh = true;
		const detail = '/api/v1/database-instances/db-a';
		transport.get.mockImplementation((path, _token, _project, options) => {
			if (path !== detail) return Promise.resolve([]);
			if (options?.cache === 'no-store') return Promise.reject(new ApiError(404, 'missing'));
			return Promise.resolve({ id: 'db-a', name: 'transitioning-db', status: 'BUILD',
				datastore: { type: 'mysql', version: '8.0' }, flavor_id: 'small', size: 20, created_at: '2026-01-01T00:00:00Z' });
		});
		render(DbInstanceDetailPanel, { instanceId: 'db-a', token: 'token-a', projectId: 'project-a' });
		await settleAssignments();
		expect(screen.getByText('transitioning-db')).toBeTruthy();
		const initialReads = transport.get.mock.calls.length;
		await vi.advanceTimersByTimeAsync(4_000);
		await settleAssignments();
		expect(transport.get.mock.calls.slice(initialReads)).toEqual([
			[detail, 'token-a', 'project-a', expect.objectContaining({ cache: 'no-store', signal: expect.any(AbortSignal) })],
		]);
		expect(screen.getByText(t('instance.notFound'))).toBeTruthy();
		await vi.advanceTimersByTimeAsync(8_000);
		expect(transport.get).toHaveBeenCalledTimes(initialReads + 1);
	});

	it('shows populated backup rows without waiting for the auto-backup policy', async () => {
		const policy = Promise.withResolvers<unknown>();
		transport.get.mockImplementation((path: string) => {
			if (path.endsWith('/auto-backup')) return policy.promise;
			if (path.endsWith('/backups')) return Promise.resolve([{ id: 'backup-a', name: 'available-backup', status: 'COMPLETED', size: 10, created_at: '2026-01-01T00:00:00Z' }]);
			if (path.endsWith('/db-a')) return Promise.resolve({ id: 'db-a', name: 'db-with-policy', status: 'ACTIVE', datastore: { type: 'mysql' }, size: 20 });
			return Promise.resolve([]);
		});
		render(DbInstanceDetailPanel, { instanceId: 'db-a', token: 'token', projectId: 'project-a', active: 'backups' });
		await within(await screen.findByRole('table')).findByText('available-backup');
		const control = screen.getByTitle(t('auto.enable')) as HTMLButtonElement;
		expect(control.disabled).toBe(true);
		expect(screen.queryByText(t('state.disabled'))).toBeNull();
		policy.resolve(null);
		await screen.findByText(t('state.disabled'));
		expect(control.disabled).toBe(false);
	});

	it.each([404, 503])('does not reload after an empty flavor response and keeps HTTP%s outcome honest', async (status) => {
		const reads = serveEmptyCatalog(status);
		render(DbInstanceDetailPanel, { instanceId: 'db-a', token: 'token-a', projectId: 'project-a' });
		await screen.findByText(t(status === 404 ? 'instance.notFound' : 'instances.loadFailed'));
		await settleAssignments();
		expect(reads.get(JSON.stringify(['/api/v1/database-instances/flavors', 'token-a', 'project-a']))).toBe(1);
		expect(reads.get(JSON.stringify(['/api/v1/database-instances/db-a', 'token-a', 'project-a']))).toBe(1);
		expect(screen.queryByText('PRIVATE-UPSTREAM-DETAIL')).toBeNull();
		if (status === 503) {
			expect(screen.queryByText(t('instance.notFound'))).toBeNull();
			expect(screen.getByRole('alert').textContent).toContain(t('instances.loadFailed'));
		}
	});

	it.each(['instanceId', 'token', 'projectId'] as const)('still reloads once when the %s input changes', async (field) => {
		serveEmptyCatalog(404);
		const original = { instanceId: 'db-a', token: 'token-a', projectId: 'project-a' };
		const panel = render(DbInstanceDetailPanel, original);
		await screen.findByText(t('instance.notFound'));
		await settleAssignments();
		const before = transport.get.mock.calls.filter(([path]) => path === '/api/v1/database-instances/db-a').length;
		expect(before).toBe(1);
		const next = { ...original, [field]: field === 'instanceId' ? 'db-b' : field === 'token' ? 'token-b' : 'project-b' };
		await panel.rerender(next);
		await waitFor(() => expect(transport.get.mock.calls.filter(([path, token, project]) =>
			path === `/api/v1/database-instances/${next.instanceId}` && token === next.token && project === next.projectId
		)).toHaveLength(1));
		await settleAssignments();
		expect(transport.get.mock.calls.filter(([path, token, project]) =>
			path === `/api/v1/database-instances/${next.instanceId}` && token === next.token && project === next.projectId
		)).toHaveLength(1);
	});
});

describe('database detail table conditions', () => {
	it('preserves regex, exact filters and sorting across bearer refresh and resets on a new instance', async () => {
		const backup = { id: 'backup-a', name: 'daily-primary', status: 'COMPLETED', size: 10, created_at: '2026-01-01T00:00:00Z' };
		transport.get.mockImplementation((path: string) => {
			if (/\/database-instances\/db-[ab]$/.test(path)) return Promise.resolve({
				id: path.endsWith('db-b') ? 'db-b' : 'db-a', name: 'database-parent', status: 'ACTIVE',
				datastore: { type: 'mysql', version: '8.0' }, flavor_id: 'small', size: 20, created_at: '2026-01-01T00:00:00Z',
			});
			if (path.endsWith('/backups')) return Promise.resolve([backup, { ...backup, id: 'backup-b', name: 'weekly-secondary', status: 'FAILED', size: 30 }]);
			if (path.endsWith('/users')) return Promise.resolve([{ name: 'app-user', host: '%', databases: [{ name: 'app-data' }] }]);
			if (path.endsWith('/databases')) return Promise.resolve([{ name: 'app-data', character_set: 'utf8', collate: 'utf8_general_ci' }]);
			if (path.endsWith('/auto-backup')) return Promise.resolve(null);
			return Promise.resolve([]);
		});
		const panel = render(DbInstanceDetailPanel, { instanceId: 'db-a', token: 'token-a', projectId: 'project-a' });
		await screen.findByText('database-parent');
		expect(transport.get.mock.calls.map(([path]) => path).sort()).toEqual(['/api/v1/database-instances/db-a', '/api/v1/database-instances/flavors']);
		async function open(tab: 'users' | 'databases' | 'backups') {
			await fireEvent.click(screen.getByRole('tab', { name: t(tab === 'users' ? 'users.title' : `labels.${tab}`) }));
			const selector = `#database-detail-${tab}-search`;
			await waitFor(() => expect(panel.container.querySelector(selector)).toBeTruthy());
			return panel.container.querySelector(selector) as HTMLInputElement;
		}
		await fireEvent.input(await open('users'), { target: { value: '^app-' } });
		await fireEvent.input(await open('databases'), { target: { value: '^app-data$' } });
		const backupSearch = await open('backups');
		await fireEvent.input(backupSearch, { target: { value: '^daily|^weekly' } });
		const table = screen.getByRole('table');
		expect(table.closest('.responsive-table')?.classList.contains('responsive-table-embedded')).toBe(true);
		expect(panel.container.querySelectorAll('.responsive-table-embedded')).toHaveLength(1);
		await fireEvent.click(within(table).getByRole('button', { name: common('table.sortColumn', { column: t('labels.size'), direction: common('table.none') }) }));
		await fireEvent.click(within(table).getByRole('button', { name: common('table.sortColumn', { column: t('labels.size'), direction: common('table.ascending') }) }));
		await fireEvent.click(within(table).getByRole('button', { name: common('table.filterColumn', { column: t('labels.status') }) }));
		await fireEvent.click(within(screen.getByRole('dialog')).getByRole('checkbox', { name: 'COMPLETED' }));
		await fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
		expect(within(table).queryByText('weekly-secondary')).toBeNull();
		await panel.rerender({ instanceId: 'db-a', token: 'token-renewed', projectId: 'project-a' });
		await settleAssignments();
		expect(backupSearch.value).toBe('^daily|^weekly');
		expect(within(screen.getByRole('table')).queryByText('weekly-secondary')).toBeNull();
		expect(screen.getByRole('table').querySelector('th[aria-sort="descending"]')).toBeTruthy();
		await fireEvent.input(backupSearch, { target: { value: '[' } });
		const invalid = within(screen.getByRole('table'));
		expect(invalid.getAllByRole('row')).toHaveLength(2);
		expect(invalid.queryByText('daily-primary')).toBeNull();
		expect(invalid.getByText(common('table.noMatches'))).toBeTruthy();
		expect(screen.getByText(common('table.regexError'))).toBeTruthy();
		await fireEvent.input(backupSearch, { target: { value: '^daily' } });
		expect(within(screen.getByRole('table')).getByText('daily-primary')).toBeTruthy();
		expect((await open('users')).value).toBe('^app-');
		expect((await open('databases')).value).toBe('^app-data$');
		await open('backups');
		await panel.rerender({ instanceId: 'db-b', token: 'token-renewed', projectId: 'project-a' });
		await settleAssignments();
		expect((panel.container.querySelector('#database-detail-backups-search') as HTMLInputElement).value).toBe('');
		expect(within(screen.getByRole('table')).getByText('weekly-secondary')).toBeTruthy();
	});
});
