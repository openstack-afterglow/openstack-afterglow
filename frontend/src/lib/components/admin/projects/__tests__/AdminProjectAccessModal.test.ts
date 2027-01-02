import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { auth } from '$lib/stores/auth';
import { ApiError } from '$lib/api/client';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	post: vi.fn(),
	delete: vi.fn(),
	put: vi.fn(),
}));

vi.mock('$lib/api/client', () => ({
	api: mocks,
	ApiError: class ApiError extends Error { constructor(_status: number, message: string) { super(message); } },
}));

import AdminProjectAccessModal from '../AdminProjectAccessModal.svelte';

const project = {
	id: 'p1',
	name: 'agent',
	description: '',
	enabled: true,
	domain_id: 'domain-a',
	created_at: null,
};

const defaultRoles = [
	{ id: 'r-lb', name: 'load-balancer_member' },
	{ id: 'r-admin', name: 'admin' },
	{ id: 'r-reader', name: 'reader' },
	{ id: 'r-member', name: 'member' },
];

let members: Array<Record<string, unknown>>;
let roles: Array<{ id: string; name: string; retired?: boolean; assignable?: boolean }>;

function renderModal() {
	return render(AdminProjectAccessModal, { project, domainId: 'domain-a', onClose: vi.fn() });
}

describe('AdminProjectAccessModal', () => {
	beforeEach(() => {
		vi.clearAllMocks();
		members = [
			{ user_id: 'u2', user_name: 'pieroot', role_id: 'r-admin', role_name: 'admin', type: 'user' },
			{ user_id: 'u2', user_name: 'pieroot', role_id: 'r-reader', role_name: 'reader', type: 'user' },
			{ user_id: 'group:g1', user_name: '[그룹] AGENT', role_id: 'r-member', role_name: 'member', type: 'group', group_id: 'g1' },
		];
		roles = defaultRoles;
		mocks.get.mockImplementation((url: string) => {
			if (url === '/api/v1/admin/projects/p1/members?domain_id=domain-a') return Promise.resolve(members);
			if (url === '/api/v1/admin/domains/domain-a/members') {
				return Promise.resolve({ domain_id: 'domain-a', items: [{ id: 'u1', name: 'dustywindow', domain_id: 'personal-home' }, { id: 'u2', name: 'pieroot', domain_id: 'domain-a' }] });
			}
			if (url === '/api/v1/admin/roles?domain_id=domain-a') return Promise.resolve(roles);
			if (url === '/api/v1/admin/groups?domain_id=domain-a') return Promise.resolve([{ id: 'g1', name: 'AGENT', description: '', domain_id: 'domain-a' }]);
			throw new Error(`Unexpected GET ${url}`);
		});
		mocks.post.mockResolvedValue({ status: 'assigned' });
		mocks.delete.mockResolvedValue({ status: 'revoked' });
		auth.set({
			token: 'token',
			accessExpiresAt: null,
			userId: 'admin',
			username: 'admin',
			projectId: 'admin-project',
			projectName: 'Admin',
			availableProjects: [],
			roles: ['admin'],
			isSystemAdmin: true,
			federated: false, domainId: 'domain-1', domainName: 'Domain', isDomainManager: false,
		});
	});

	it('adds an explicitly joined foreign-home user as reader with one click', async () => {
		renderModal();
		await screen.findByRole('button', { name: 'dustywindow reader로 추가' });

		await fireEvent.click(screen.getByRole('button', { name: 'dustywindow reader로 추가' }));

		await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
			'/api/v1/admin/roles/assign?domain_id=domain-a',
			{ user_id: 'u1', project_id: 'p1', role_id: 'r-reader', domain_id: 'domain-a' },
			'token',
			'admin-project',
		));
		expect(screen.queryByRole('dialog', { name: /역할 선택/ })).toBeNull();
		expect(mocks.get.mock.calls.filter(([url]) => url === '/api/v1/admin/projects/p1/members?domain_id=domain-a')).toHaveLength(2);
	});

	it('groups a principal roles into one row and marks existing users assigned', async () => {
		renderModal();
		await screen.findByRole('button', { name: 'pieroot 권한' });

		expect(screen.getAllByRole('button', { name: 'pieroot 권한' })).toHaveLength(1);
		const row = screen.getByRole('button', { name: 'pieroot 권한' }).parentElement?.parentElement as HTMLElement;
		expect(within(row).getByText('admin')).toBeTruthy();
		expect(within(row).getByText('reader')).toBeTruthy();
		expect(screen.getByText('할당됨')).toBeTruthy();
		expect(screen.queryByRole('button', { name: 'pieroot reader로 추가' })).toBeNull();
	});

	it('locks reader and immediately toggles other user roles', async () => {
		renderModal();
		await screen.findByRole('button', { name: 'pieroot 권한' });
		await fireEvent.click(screen.getByRole('button', { name: 'pieroot 권한' }));

		const dialog = screen.getByRole('dialog', { name: 'pieroot — 세부 권한' });
		expect(within(dialog).getByRole('checkbox', { name: 'reader' })).toMatchObject({ checked: true, disabled: true });
		expect(within(dialog).queryByRole('checkbox', { name: 'admin' })).toBeNull();
		expect(within(dialog).getByRole('checkbox', { name: 'member' })).toMatchObject({ checked: false, disabled: false });
		expect(within(dialog).getByRole('checkbox', { name: 'load-balancer_member' })).toMatchObject({ checked: false, disabled: false });

		await fireEvent.click(within(dialog).getByRole('checkbox', { name: 'member' }));
		await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
			'/api/v1/admin/roles/assign?domain_id=domain-a',
			{ user_id: 'u2', project_id: 'p1', role_id: 'r-member', domain_id: 'domain-a' },
			'token',
			'admin-project',
		));
	});

	it('routes group principals through group role endpoints', async () => {
		renderModal();
		await screen.findByRole('button', { name: '[그룹] AGENT 권한' });
		await fireEvent.click(screen.getByRole('button', { name: '[그룹] AGENT 권한' }));
		await fireEvent.click(screen.getByRole('checkbox', { name: 'reader' }));

		await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
			'/api/v1/admin/roles/assign-group?domain_id=domain-a',
			{ group_id: 'g1', project_id: 'p1', role_id: 'r-reader', domain_id: 'domain-a' },
			'token',
			'admin-project',
		));
	});

	it.each([
		['user', 'admin'], ['user', 'ADMIN'], ['group', 'admin'], ['group', 'ADMIN'],
	] as const)('omits unassigned native %s %s while permitting custom admin', async (type, name) => {
		members = members.filter((member) => member.role_id !== 'r-admin');
		roles = [...defaultRoles.map((role) => role.id === 'r-admin' ? { ...role, name } : role), { id: 'r-custom-admin', name: 'lumen-custom_admin' }];
		renderModal();
		const principalName = type === 'group' ? '[그룹] AGENT' : 'pieroot';
		await fireEvent.click(await screen.findByRole('button', { name: `${principalName} 권한` }));
		const dialog = screen.getByRole('dialog', { name: `${principalName} — 세부 권한` });
		expect(within(dialog).queryByRole('checkbox', { name })).toBeNull();
		expect(within(dialog).queryByText(name, { exact: true })).toBeNull();
		expect(mocks.post).not.toHaveBeenCalled();
		expect(mocks.delete).not.toHaveBeenCalled();
		const customAdmin = within(dialog).getByRole('checkbox', { name: 'lumen-custom_admin' });
		expect(customAdmin).toMatchObject({ checked: false, disabled: false });
		await fireEvent.click(customAdmin);
		await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
			`/api/v1/admin/roles/${type === 'group' ? 'assign-group' : 'assign'}?domain_id=domain-a`,
			{ [type === 'group' ? 'group_id' : 'user_id']: type === 'group' ? 'g1' : 'u2', project_id: 'p1', role_id: 'r-custom-admin', domain_id: 'domain-a' },
			'token',
			'admin-project',
		));
		expect(mocks.post).toHaveBeenCalledOnce();
	});

	it.each(['user', 'group'] as const)('omits existing %s admin without revoking it during unrelated edits', async (type) => {
		const principalName = type === 'group' ? '[그룹] AGENT' : 'pieroot';
		const base = { user_id: type === 'group' ? 'group:g1' : 'u2', user_name: principalName, type, ...(type === 'group' ? { group_id: 'g1' } : {}) };
		members = [
			{ ...base, role_id: 'r-admin', role_name: 'admin' },
			{ ...base, role_id: 'r-reader', role_name: 'reader' },
			{ ...base, role_id: 'r-custom-admin', role_name: 'lumen-custom_admin' },
			{ ...base, role_id: 'r-project-admin', role_name: 'project_admin' },
		];
		roles = [...defaultRoles, { id: 'r-custom-admin', name: 'lumen-custom_admin' }, { id: 'r-project-admin', name: 'project_admin' }];
		renderModal();
		await fireEvent.click(await screen.findByRole('button', { name: `${principalName} 권한` }));
		const dialog = screen.getByRole('dialog', { name: `${principalName} — 세부 권한` });
		expect(within(dialog).queryByRole('checkbox', { name: 'admin' })).toBeNull();
		await fireEvent.click(within(dialog).getByRole('checkbox', { name: 'member' }));
		await waitFor(() => expect(mocks.post).toHaveBeenCalledOnce());
		expect(members.some((member) => member.role_id === 'r-admin')).toBe(true);
		expect(within(dialog).getByRole('checkbox', { name: 'reader' })).toMatchObject({ checked: true, disabled: true });
		expect(within(dialog).getByRole('checkbox', { name: 'lumen-custom_admin' })).toMatchObject({ checked: true, disabled: false });
		expect(within(dialog).getByRole('checkbox', { name: 'project_admin' })).toMatchObject({ checked: true, disabled: false });
		expect(mocks.delete).not.toHaveBeenCalled();
	});

	it.each(['user', 'group'] as const)('preserves retired %s assignments during unrelated edits and revokes them only on explicit principal removal', async type => {
		const principalName = type === 'group' ? '[그룹] AGENT' : 'pieroot';
		const base = { user_id: type === 'group' ? 'group:g1' : 'u2', user_name: principalName, type, ...(type === 'group' ? { group_id: 'g1' } : {}) };
		members = [{ ...base, role_id: 'old', role_name: 'lumen_admin' }];
		roles = [...defaultRoles,
			{ id: 'old', name: 'lumen_admin', retired: false, assignable: true },
			{ id: 'flagged', name: 'operator_retired', retired: true },
			{ id: 'hidden', name: 'operator_hidden', assignable: false },
			{ id: 'custom', name: 'lumen-custom_admin' }
		];
		renderModal();
		const remove = await screen.findByRole('button', { name: `${principalName} 제거` }) as HTMLButtonElement;
		expect(remove.disabled).toBe(false);
		await fireEvent.click(screen.getByRole('button', { name: `${principalName} 권한` }));
		const detail = within(screen.getByRole('dialog', { name: `${principalName} — 세부 권한` }));
		for (const name of ['lumen_admin', 'operator_retired', 'operator_hidden']) expect(detail.queryByRole('checkbox', { name })).toBeNull();
		expect(detail.getByText('lumen_admin')).toBeTruthy();
		await fireEvent.click(detail.getByRole('checkbox', { name: 'lumen-custom_admin' }));
		await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
			`/api/v1/admin/roles/${type === 'group' ? 'assign-group' : 'assign'}?domain_id=domain-a`,
			{ [type === 'group' ? 'group_id' : 'user_id']: type === 'group' ? 'g1' : 'u2', project_id: 'p1', role_id: 'custom', domain_id: 'domain-a' },
			'token', 'admin-project'
		));
		expect(mocks.delete).not.toHaveBeenCalled();
		expect(members.some(row => row.role_id === 'old')).toBe(true);
		await fireEvent.click(detail.getByRole('button', { name: '닫기' }));
		await fireEvent.click(remove);
		await waitFor(() => expect(mocks.delete).toHaveBeenCalledWith(
			`/api/v1/admin/roles/${type === 'group' ? 'assign-group' : 'assign'}?project_id=p1&role_id=old&${type === 'group' ? 'group_id=g1' : 'user_id=u2'}&domain_id=domain-a`,
			'token', 'admin-project'
		));
	});

	it('announces saving the reader role on a group until the request settles', async () => {
		const request = Promise.withResolvers<unknown>();
		mocks.post.mockReturnValueOnce(request.promise);
		renderModal();
		await fireEvent.click(await screen.findByRole('button', { name: '[그룹] AGENT 권한' }));
		const dialog = screen.getByRole('dialog', { name: '[그룹] AGENT — 세부 권한' });
		await fireEvent.click(within(dialog).getByRole('checkbox', { name: 'reader' }));
		expect(within(dialog).getByRole('status').textContent).toContain('저장 중...');
		members.push({ user_id: 'group:g1', user_name: '[그룹] AGENT', role_id: 'r-reader', role_name: 'reader', type: 'group', group_id: 'g1' });
		request.resolve({ status: 'assigned' });
		await waitFor(() => expect(within(dialog).queryByText('저장 중...')).toBeNull());
		expect(within(dialog).getByRole('checkbox', { name: 'reader' })).toMatchObject({ checked: true, disabled: true });
	});

	it('fails closed when the reader role is missing', async () => {
		roles = defaultRoles.filter((role) => role.name !== 'reader');
		renderModal();
		const warning = await screen.findByText('reader 역할을 찾을 수 없어 멤버를 추가할 수 없습니다. Keystone 역할 목록을 확인하세요.');
		expect(warning.closest('[role="status"]')).toBeTruthy();
		expect((screen.getByRole('button', { name: 'dustywindow reader로 추가' }) as HTMLButtonElement).disabled).toBe(true);
	});

	it('removes every role assigned to a principal', async () => {
		renderModal();
		await screen.findByRole('button', { name: 'pieroot 제거' });
		await fireEvent.click(screen.getByRole('button', { name: 'pieroot 제거' }));

		await waitFor(() => expect(mocks.delete).toHaveBeenCalledWith(
			'/api/v1/admin/roles/assign?project_id=p1&role_id=r-admin&user_id=u2&domain_id=domain-a',
			'token',
			'admin-project',
		));
		expect(mocks.delete).toHaveBeenCalledWith(
			'/api/v1/admin/roles/assign?project_id=p1&role_id=r-reader&user_id=u2&domain_id=domain-a',
			'token',
			'admin-project',
		);
	});
	it('rejects a membership catalog for another working domain', async () => {
		mocks.get.mockImplementation((url: string) => {
			if (url === '/api/v1/admin/domains/domain-a/members') return Promise.resolve({ domain_id: 'domain-b', items: [{ id: 'foreign', name: 'Foreign user', domain_id: 'domain-b' }] });
			if (url.includes('/roles?')) return Promise.resolve(defaultRoles);
			return Promise.resolve([]);
		});
		renderModal();
		expect(await screen.findByRole('alert')).toBeTruthy();
		expect(screen.queryByText('Foreign user')).toBeNull();
		expect(mocks.post).not.toHaveBeenCalled();
	});

	it('ignores a late old-domain catalog and preserves a native denial', async () => {
		const first = Promise.withResolvers<unknown>();
		mocks.get.mockImplementation(() => first.promise);
		const view = renderModal();
		await waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(4));
		mocks.get.mockRejectedValue(new ApiError(403, 'identity_domain_mismatch'));
		await view.rerender({ project: { ...project, domain_id: 'domain-b' }, domainId: 'domain-b', onClose: vi.fn() });
		expect(await screen.findByText('identity_domain_mismatch')).toBeTruthy();
		first.resolve([]);
		await Promise.resolve();
		expect(screen.getByText('identity_domain_mismatch')).toBeTruthy();
		expect(screen.queryByRole('button', { name: 'dustywindow reader로 추가' })).toBeNull();
	});

	it('stops a multi-role removal when its captured scope unmounts', async () => {
		const pending = Promise.withResolvers<unknown>();
		mocks.delete.mockReturnValueOnce(pending.promise);
		const view = renderModal();
		await fireEvent.click(await screen.findByRole('button', { name: 'pieroot 제거' }));
		expect(mocks.delete).toHaveBeenCalledOnce();
		view.unmount();
		pending.resolve({ status: 'revoked' });
		await Promise.resolve();
		await Promise.resolve();
		expect(mocks.delete).toHaveBeenCalledOnce();
		expect(mocks.get).toHaveBeenCalledTimes(4);
	});

	it('renders marked role assignments read-only and excludes marked user candidates', async () => {
		members = [{ user_id: 'backup', user_name: 'backup worker', role_id: 'r-member', role_name: 'member', type: 'user', system_account: { kind: 'auto_backup' } }];
		const original = mocks.get.getMockImplementation()!;
		mocks.get.mockImplementation((path: string) => path === '/api/v1/admin/domains/domain-a/members'
			? Promise.resolve({ domain_id: 'domain-a', items: [
				{ id: 'backup', name: 'backup worker', domain_id: 'accounts', system_account: { kind: 'auto_backup' } },
				{ id: 'marked-non-member', name: 'unassigned backup worker', domain_id: 'accounts', system_account: { kind: 'auto_backup' } },
			] })
			: original(path));
		renderModal();
		await screen.findByText('자동 백업용 시스템 계정');
		expect(screen.queryByRole('button', { name: 'backup worker reader로 추가' })).toBeNull();
		expect(screen.queryByText('unassigned backup worker')).toBeNull();
		expect(screen.queryByRole('button', { name: 'unassigned backup worker reader로 추가' })).toBeNull();
		const remove = screen.getByRole('button', { name: 'backup worker 제거' });
		expect(remove).toMatchObject({ disabled: true });
		await fireEvent.click(remove);
		await fireEvent.click(screen.getByRole('button', { name: 'backup worker 권한' }));
		const dialog = screen.getByRole('dialog', { name: 'backup worker — 세부 권한' });
		expect(within(dialog).getAllByRole('checkbox').every(input => (input as HTMLInputElement).disabled)).toBe(true);
		await fireEvent.click(within(dialog).getByRole('checkbox', { name: 'member' }));
		expect(mocks.post).not.toHaveBeenCalled();
		expect(mocks.delete).not.toHaveBeenCalled();
	});

	it('offers project-level manager but keeps owner-bearing roles off the checkboxes', async () => {
		roles = [
			...defaultRoles,
			{ id: 'r-manager', name: 'manager' },
			{ id: 'r-owner', name: 'project_owner' },
			{ id: 'r-padmin', name: 'project_admin' },
		] as typeof roles;
		renderModal();
		await fireEvent.click(await screen.findByRole('button', { name: 'pieroot 권한' }));
		const dialog = screen.getByRole('dialog', { name: 'pieroot — 세부 권한' });
		expect(within(dialog).queryByRole('checkbox', { name: 'project_owner' })).toBeNull();
		expect(within(dialog).getByRole('checkbox', { name: 'project_admin' })).toBeTruthy();
		await fireEvent.click(within(dialog).getByRole('checkbox', { name: 'manager' }));
		await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
			'/api/v1/admin/roles/assign?domain_id=domain-a',
			{ user_id: 'u2', project_id: 'p1', role_id: 'r-manager', domain_id: 'domain-a' },
			'token',
			'admin-project',
		));
	});

	it('keeps manager-bearing roles off the Default project, where manager is domain authority', async () => {
		roles = [
			...defaultRoles,
			{ id: 'r-manager', name: 'manager' },
			{ id: 'r-alias', name: 'ops-lead', inherited_role_ids: ['r-manager', 'r-member'] },
		] as typeof roles;
		members.push({ user_id: 'u2', user_name: 'pieroot', role_id: 'r-manager', role_name: 'manager', type: 'user' });
		render(AdminProjectAccessModal, { project: { ...project, name: 'Default' }, domainId: 'domain-a', onClose: vi.fn() });
		await fireEvent.click(await screen.findByRole('button', { name: 'pieroot 권한' }));
		const dialog = screen.getByRole('dialog', { name: 'pieroot — 세부 권한' });
		for (const name of ['manager', 'ops-lead']) expect(within(dialog).queryByRole('checkbox', { name })).toBeNull();
		expect(within(dialog).getByText('manager')).toBeTruthy();
	});

	it('designates a user as the sole project owner and reloads members', async () => {
		roles = [...defaultRoles, { id: 'r-owner', name: 'project_owner' }];
		mocks.put.mockResolvedValue({ status: 'unique', owner_user_id: 'u2' });
		renderModal();
		await fireEvent.click(await screen.findByRole('button', { name: 'pieroot 권한' }));
		const dialog = screen.getByRole('dialog', { name: 'pieroot — 세부 권한' });
		members.push({ user_id: 'u2', user_name: 'pieroot', role_id: 'r-owner', role_name: 'project_owner', type: 'user' });
		await fireEvent.click(within(dialog).getByRole('button', { name: '소유자로 지정' }));
		await waitFor(() => expect(mocks.put).toHaveBeenCalledWith(
			'/api/v1/admin/projects/p1/owner?domain_id=domain-a',
			{ user_id: 'u2' },
			'token',
			'admin-project',
		));
		expect(await within(dialog).findByText('현재 소유자')).toBeTruthy();
	});

	it('shows the server reason when owner designation is refused', async () => {
		roles = [...defaultRoles, { id: 'r-owner', name: 'project_owner' }];
		mocks.put.mockRejectedValue(new ApiError(409, 'project_ownership_native_operation_unresolved'));
		renderModal();
		await fireEvent.click(await screen.findByRole('button', { name: 'pieroot 권한' }));
		const dialog = screen.getByRole('dialog', { name: 'pieroot — 세부 권한' });
		await fireEvent.click(within(dialog).getByRole('button', { name: '소유자로 지정' }));
		expect(await within(dialog).findByText('project_ownership_native_operation_unresolved')).toBeTruthy();
	});
});
