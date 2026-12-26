import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { get, writable } from 'svelte/store';
const mocks = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: mocks }));
vi.mock('../auth', () => ({
	auth: writable({ token: 'a', projectId: 'a', userId: 'u', roles: ['member'], isSystemAdmin: false }),
	authReady: writable(true), projectSwitching: writable(false),
}));
import { auth, authReady, projectSwitching } from '../auth';
import { serviceCapabilities, serviceDenials, projectPermissions, canManageProject, firstPermissionServices } from '../servicePermissions';
const settle = async () => { await Promise.resolve(); await Promise.resolve(); };
import type { ProjectPermissions } from '../servicePermissions';
const permissions = (leaves: string[]): ProjectPermissions => ({ is_owner: false, is_manager: false, can_write: true, service_permissions: { lumen: leaves } });
let stop: (() => void) | undefined;
beforeEach(() => { vi.resetAllMocks(); auth.update(state => ({ ...state, token: 'a', projectId: 'a', userId: 'u', roles: ['member'], isSystemAdmin: false })); authReady.set(true); projectSwitching.set(false); });
afterEach(() => { stop?.(); stop = undefined; });
describe('API leaf service capabilities', () => {
	it('requires current project owner or manager authority even for a system administrator in user mode', async () => {
		auth.update(state => ({ ...state, isSystemAdmin: true }));
		mocks.get.mockResolvedValue(permissions([]));
		stop = canManageProject.subscribe(() => {}); await settle();
		expect(get(canManageProject)).toBe(false);
		mocks.get.mockResolvedValue({ ...permissions([]), is_manager: true });
		auth.update(state => ({ ...state, projectId: 'managed-project' })); await settle();
		expect(get(canManageProject)).toBe(true);
		projectSwitching.set(true);
		expect(get(canManageProject)).toBe(false);
	});
	it('uses server-granted leaves for a zero-role administrator in the selected project, never its cached admin flag', async () => {
		auth.update(state => ({ ...state, projectId: 'unentitled-target', roles: [], isSystemAdmin: true }));
		const pending = Promise.withResolvers<ProjectPermissions>();
		mocks.get.mockReturnValueOnce(pending.promise);
		stop = serviceCapabilities.subscribe(() => {});
		const leaves = ['lumen-resources_admin', 'drover-clusters_admin', 'waygate-gateways_admin', 'palimpsest-keys_admin'];
		for (const leaf of leaves) expect(get(serviceCapabilities)(leaf)).toBe(false);
		expect(mocks.get).toHaveBeenCalledWith('/api/v1/projects/current/permissions', 'a', 'unentitled-target', { refresh: true });
		pending.resolve({ is_owner: false, is_manager: false, can_write: true, service_permissions: {
			lumen: [leaves[0]], drover: [leaves[1]], waygate: [leaves[2]], palimpsest: [leaves[3]],
		} });
		await settle();
		for (const leaf of leaves) expect(get(serviceCapabilities)(leaf)).toBe(true);
		authReady.set(false);
		for (const leaf of leaves) expect(get(serviceCapabilities)(leaf)).toBe(false);
	});
	it('does not infer missing service leaves from a verified system administrator flag', async () => {
		auth.update(state => ({ ...state, roles: [], isSystemAdmin: true }));
		mocks.get.mockResolvedValue(permissions([]));
		stop = serviceCapabilities.subscribe(() => {}); await settle();
		for (const leaf of ['lumen-resources_admin', 'drover-clusters_admin', 'waygate-gateways_admin', 'palimpsest-keys_admin']) {
			expect(get(serviceCapabilities)(leaf)).toBe(false);
			expect(get(serviceDenials)(leaf)).toBe(true);
		}
	});
	it('never substitutes native member writes for service permission and honors narrow leaves', async () => {
		mocks.get.mockResolvedValue(permissions(['lumen-chat_user']));
		stop = serviceCapabilities.subscribe(() => {});
		expect(get(serviceCapabilities)('lumen-chat_user')).toBe(false);
		expect(get(serviceDenials)('lumen-chat_user')).toBe(false);
		await settle();
		expect(get(serviceCapabilities)('lumen-chat_user')).toBe(true);
		expect(get(serviceCapabilities)('lumen-images_user')).toBe(false);
		expect(get(serviceDenials)('lumen-images_user')).toBe(true);
		expect(get(serviceCapabilities)('lumen-tools_user')).toBe(false);
		expect(get(serviceCapabilities)('waygate-clients_editor')).toBe(false);
	});
	it('clears grants synchronously across A → B → A and ignores late responses', async () => {
		const old = Promise.withResolvers<ProjectPermissions>();
		const current = Promise.withResolvers<ProjectPermissions>();
		mocks.get.mockReturnValueOnce(old.promise).mockResolvedValueOnce(permissions([])).mockReturnValueOnce(current.promise);
		stop = serviceCapabilities.subscribe(() => {});
		auth.update(state => ({ ...state, projectId: 'b' }));
		auth.update(state => ({ ...state, projectId: 'a' }));
		old.resolve(permissions(['lumen-resources_admin'])); await settle();
		expect(get(serviceCapabilities)('lumen-resources_admin')).toBe(false);
		current.resolve(permissions(['lumen-chat_user'])); await settle();
		expect(get(serviceCapabilities)('lumen-chat_user')).toBe(true);
		projectSwitching.set(true);
		expect(get(serviceCapabilities)('lumen-chat_user')).toBe(false);
		expect(get(serviceDenials)('lumen-chat_user')).toBe(false);
	});
	it('fails closed on provider errors and does not invent a Palimpsest system-admin bypass', async () => {
		auth.update(state => ({ ...state, isSystemAdmin: true }));
		mocks.get.mockRejectedValue(new Error('unavailable'));
		stop = serviceCapabilities.subscribe(() => {}); await settle();
		expect(get(projectPermissions).error).toBe('unavailable');
		expect(get(projectPermissions).loading).toBe(false);
		expect(get(serviceCapabilities)('palimpsest-keys_admin')).toBe(false);
		expect(get(serviceCapabilities)('drover-clusters_admin')).toBe(false);
		expect(get(serviceDenials)('drover-clusters_admin')).toBe(false);
	});
	it('keeps an unavailable native service distinct from denial without disabling healthy services', async () => {
		mocks.get.mockResolvedValue({
			is_owner: true, is_manager: true, can_write: true,
			service_permissions: { lumen: [], drover: ['drover-inventory_reader'] },
			service_permission_errors: { lumen: 'permission_check_unavailable' },
		});
		stop = serviceCapabilities.subscribe(() => {}); await settle();
		expect(get(serviceCapabilities)('lumen-chat_user')).toBe(false);
		expect(get(serviceDenials)('lumen-chat_user')).toBe(false);
		expect(get(serviceCapabilities)('drover-inventory_reader')).toBe(true);
		expect(get(serviceDenials)('drover-clusters_editor')).toBe(true);
	});
	it('blocks actions during same-identity token renewal without falsely reporting revocation', async () => {
		const pending = Promise.withResolvers<ProjectPermissions>();
		mocks.get.mockResolvedValueOnce(permissions(['lumen-audio_user'])).mockReturnValueOnce(pending.promise);
		stop = serviceCapabilities.subscribe(() => {}); await settle();
		expect(get(serviceCapabilities)('lumen-audio_user')).toBe(true);
		auth.update(state => ({ ...state, token: 'renewed' }));
		expect(get(serviceCapabilities)('lumen-audio_user')).toBe(false);
		expect(get(serviceDenials)('lumen-audio_user')).toBe(false);
		pending.resolve(permissions([])); await settle();
		expect(get(serviceCapabilities)('lumen-audio_user')).toBe(false);
		expect(get(serviceDenials)('lumen-audio_user')).toBe(true);
	});
	it('ignores the old project failure without settling a newer project request', async () => {
		const old = Promise.withResolvers<ProjectPermissions>();
		const current = Promise.withResolvers<ProjectPermissions>();
		mocks.get.mockReturnValueOnce(old.promise).mockReturnValueOnce(current.promise);
		stop = serviceCapabilities.subscribe(() => {});
		auth.update(state => ({ ...state, projectId: 'b' }));
		old.reject(new Error('old project denied')); await settle();
		expect(get(projectPermissions)).toEqual({ permissions: null, loading: true, error: '' });
		current.resolve(permissions(['lumen-chat_user'])); await settle();
		expect(get(projectPermissions).loading).toBe(false);
		expect(get(projectPermissions).error).toBe('');
		expect(get(serviceCapabilities)('lumen-chat_user')).toBe(true);
	});
	it('keeps a timed-out service unavailable, then reads only that service again', async () => {
		const follow = Promise.withResolvers<ProjectPermissions>();
		mocks.get.mockResolvedValueOnce({ ...permissions(['lumen-chat_user']), service_permissions: { lumen: ['lumen-chat_user'], waygate: [] },
			service_permission_errors: { waygate: 'policy_timeout', drover: 'service_disabled' } });
		mocks.get.mockReturnValueOnce(follow.promise);
		stop = serviceCapabilities.subscribe(() => {}); await settle();
		expect(get(serviceCapabilities)('lumen-chat_user')).toBe(true);
		expect(get(serviceCapabilities)('waygate-gateways_reader')).toBe(false);
		expect(get(serviceDenials)('waygate-gateways_reader')).toBe(false);
		expect(mocks.get).toHaveBeenLastCalledWith('/api/v1/projects/current/permissions?services=waygate', 'a', 'a', { refresh: true });
		follow.resolve({ ...permissions([]), service_permissions: { waygate: ['waygate-gateways_reader'] }, service_permission_errors: {} });
		await settle(); await settle();
		expect(get(serviceCapabilities)('waygate-gateways_reader')).toBe(true);
		expect(get(serviceCapabilities)('lumen-chat_user')).toBe(true);
		expect(get(projectPermissions).permissions?.service_permission_errors).toEqual({ drover: 'service_disabled' });
	});
	it('reads only Lumen first on the chat page, then the deferred services, without denying them meanwhile', async () => {
		window.history.replaceState(null, '', '/dashboard/chat');
		try {
			const rest = Promise.withResolvers<ProjectPermissions>();
			mocks.get.mockResolvedValueOnce({ ...permissions(['lumen-chat_user']),
				service_permission_errors: { waygate: 'policy_deferred', drover: 'policy_deferred', palimpsest: 'service_disabled' } });
			mocks.get.mockReturnValueOnce(rest.promise);
			stop = serviceCapabilities.subscribe(() => {}); await settle();
			expect(mocks.get).toHaveBeenNthCalledWith(1, '/api/v1/projects/current/permissions?first=lumen', 'a', 'a', { refresh: true });
			expect(get(serviceCapabilities)('lumen-chat_user')).toBe(true);
			expect(get(serviceDenials)('waygate-gateways_reader')).toBe(false);
			expect(mocks.get).toHaveBeenLastCalledWith('/api/v1/projects/current/permissions?services=waygate,drover', 'a', 'a', { refresh: true });
			rest.resolve({ ...permissions([]), service_permissions: { waygate: ['waygate-gateways_reader'], drover: [] }, service_permission_errors: {} });
			await settle(); await settle();
			expect(get(serviceCapabilities)('waygate-gateways_reader')).toBe(true);
			expect(get(serviceDenials)('drover-clusters_reader')).toBe(true);
			expect(get(projectPermissions).permissions?.service_permission_errors).toEqual({ palimpsest: 'service_disabled' });
		} finally {
			window.history.replaceState(null, '', '/');
		}
	});
	it.each([
		['/dashboard/chat', 'lumen'], ['/dashboard/chat/projects/7', 'lumen'],
		['/dashboard/chat/audio', null], ['/dashboard/chat/settings', null], ['/dashboard', null],
	])('limits page-first reads to chat-scoped routes (%s)', (path, expected) => {
		expect(firstPermissionServices(path)).toBe(expected);
	});
});
