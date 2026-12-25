import { beforeEach, describe, expect, it, vi } from 'vitest';
const { api } = vi.hoisted(() => ({ api: { get: vi.fn(), put: vi.fn(), post: vi.fn() } }));
vi.mock('../client', () => ({ api }));
import { workspaceIam, adminDomainBudgets, clearedFields, derivedBackupGigabytes, domainRoom, quotaBlocked, type DomainBudgets } from '../workspaceIam';
import type { IamSession } from '../domainIam';

const session = (overrides: Partial<IamSession> = {}): IamSession => ({ token: () => 'token', domainId: 'domain', userId: 'user', isCurrent: () => true, canSubmit: () => true, ...overrides });
beforeEach(() => vi.resetAllMocks());

describe('workspace quota API authority and mutation contracts', () => {
	it('blocks writes during revalidation but allows current observations', async () => {
		const client = workspaceIam(session({ canSubmit: () => false }));
		await client.budgets();
		await expect(client.defaults(0, {})).rejects.toMatchObject({ name: 'AbortError' });
		await expect(client.saveProject('project', { instances: 0 })).rejects.toMatchObject({ name: 'AbortError' });
		expect(api.put).not.toHaveBeenCalled();
	});
	it('fences stale successes and stale failures after revocation', async () => {
		for (const failure of [false, true]) {
			let current = true;
			const { promise, resolve, reject } = Promise.withResolvers<unknown>();
			api.get.mockReturnValue(promise);
			const read = workspaceIam(session({ isCurrent: () => current })).resources();
			current = false;
			if (failure) reject(new Error('stale forbidden')); else resolve({ private: 'stale data' });
			await expect(read).rejects.toMatchObject({ name: 'AbortError' });
		}
	});
	it('fences forecast responses after authority changes', async () => {
		let current = true;
		const pending = Promise.withResolvers<unknown>();
		api.get.mockReturnValue(pending.promise);
		const read = workspaceIam(session({ isCurrent: () => current })).forecast();
		current = false;
		pending.resolve({ domain_id: 'domain', entries: [] });
		await expect(read).rejects.toMatchObject({ name: 'AbortError' });
	});
	it('does not dispatch an admin action after the selected domain or authority changes', async () => {
		const client = adminDomainBudgets('domain', { token: () => 'token', projectId: () => undefined, isCurrent: () => false });
		await expect(client.load()).rejects.toMatchObject({ name: 'AbortError' });
		await expect(client.save(0, {})).rejects.toMatchObject({ name: 'AbortError' });
		await expect(client.reconcile('op')).rejects.toMatchObject({ name: 'AbortError' });
		expect(api.get).not.toHaveBeenCalled(); expect(api.put).not.toHaveBeenCalled(); expect(api.post).not.toHaveBeenCalled();
	});
	it.each(['defaults', 'project'] as const)('rechecks write authority immediately before dispatching native %s', async action => {
		let allowed = true;
		const client = workspaceIam(session({ canSubmit: () => allowed }));
		api.put.mockImplementation(async (_path, _body, _token, _projectId, options) => {
			allowed = false;
			options.beforeDispatch();
			throw new Error('native dispatch must not run');
		});
		await expect(action === 'defaults' ? client.defaults(1, { cores: 8, ram: 16384 }) : client.saveProject('project', { cores: 8, ram: 16384 })).rejects.toMatchObject({ name: 'AbortError' });
		expect(api.put).toHaveBeenCalledOnce();
		expect(api.put.mock.calls[0][4]).toEqual({ replayOnUnauthorized: false, beforeDispatch: expect.any(Function) });
	});
	it('honors durable blockers independently of recent operation history', () => {
		const data = { allocation_blocked: true, operations: [] } as unknown as DomainBudgets;
		expect(quotaBlocked(data)).toBe(true);
		expect(quotaBlocked({ ...data, allocation_blocked: false })).toBe(false);
	});
	it('derives the room of a project without guessing unknown or unlimited values', () => {
		const data = { ceilings: { backups: 10, cores: -1 }, allocations: { backups: { limit: 8, status: 'ready' } }, project_allocations: { a: { backups: { limit: 3, in_use: 1 } } } } as unknown as DomainBudgets;
		expect(domainRoom(data, 'a', 'backups')).toBe(5);
		expect(domainRoom(data, 'a', 'cores')).toBeUndefined();
		expect(domainRoom(data, 'b', 'backups')).toBeNull();
		expect(domainRoom({ ...data, allocations: { backups: { limit: -1, status: 'unlimited', within_budget: false } } }, 'a', 'backups')).toBeNull();
		expect(domainRoom({ ...data, allocations: { backups: { limit: 40, status: 'ready', within_budget: false } } }, 'a', 'backups')).toBe(0);
	});
	it('names only later policy fields that a save removes and derives the backup capacity', () => {
		expect(clearedFields({ backups: 5, cores: 1 }, {})).toEqual(['backups']);
		expect(clearedFields({ backups: 5 }, { backups: 0 })).toEqual([]);
		expect([derivedBackupGigabytes(-1), derivedBackupGigabytes(0), derivedBackupGigabytes(10)]).toEqual([-1, 0, 30]);
	});
});
