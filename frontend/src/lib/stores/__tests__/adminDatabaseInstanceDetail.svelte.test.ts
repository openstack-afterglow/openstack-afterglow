import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, api } from '$lib/api/client';
import { createAdminDatabaseInstanceDetailController } from '../adminDatabaseInstanceDetailController.svelte';

vi.mock('$lib/api/client', async (original) => ({ ...(await original<typeof import('$lib/api/client')>()), api: { get: vi.fn() } }));
vi.mock('$lib/utils/experience', () => ({ beginExperienceLoad: vi.fn(), beginExperienceAction: vi.fn(), experienceState: vi.fn(), experienceApplied: vi.fn(), experienceDiscarded: vi.fn() }));

const detail = { id: 'db', name: 'Inventory', project_id: 'p' };
const get = vi.mocked(api.get);
const create = (owner = () => 'owner') => createAdminDatabaseInstanceDetailController({ instanceId: () => 'db', token: () => 'test', projectId: () => 'p', owner });

beforeEach(() => get.mockReset());

describe('administrator database detail read lanes', () => {
	it('loads detail, users and backups independently and retains settled values', async () => {
		const ctrl = create();
		const late = Promise.withResolvers<unknown>();
		get.mockResolvedValueOnce(detail).mockReturnValueOnce(late.promise).mockResolvedValueOnce([{ id: 'backup' }]);
		await ctrl.loadInstance();
		const users = ctrl.loadTab('users');
		await ctrl.loadTab('backups');
		expect(ctrl.isTabLoading('users')).toBe(true);
		expect(ctrl.isTabLoading('backups')).toBe(false);
		expect(ctrl.backups).toEqual([{ id: 'backup' }]);
		late.resolve([{ name: 'user' }]);
		await users;
		expect(ctrl.users).toEqual([{ name: 'user' }]);
		get.mockRejectedValueOnce(new ApiError(503, 'detail offline')).mockRejectedValueOnce(new ApiError(503, 'backup offline'));
		await ctrl.loadInstance();
		await ctrl.loadTab('backups');
		expect(ctrl.instance?.name).toBe('Inventory');
		expect(ctrl.loadError).toBe('detail offline');
		expect(ctrl.backups).toEqual([{ id: 'backup' }]);
		expect(ctrl.backupsReadError).toBe('backup offline');
	});

	it('discards old-owner responses and removes values on access loss', async () => {
		let owner = $state('a');
		const ctrl = create(() => owner);
		const late = Promise.withResolvers<unknown>();
		get.mockResolvedValueOnce(detail).mockReturnValueOnce(late.promise).mockResolvedValueOnce(detail);
		await ctrl.loadInstance();
		const old = ctrl.loadTab('users');
		owner = 'b';
		expect(ctrl.instance).toBeNull();
		await ctrl.loadInstance();
		late.resolve([{ name: 'private' }]);
		await old;
		expect(ctrl.users).toEqual([]);
		get.mockRejectedValueOnce(new ApiError(403, 'denied'));
		await ctrl.loadInstance();
		expect(ctrl.instance).toBeNull();
		expect(ctrl.loadError).toBe('denied');
	});
});
