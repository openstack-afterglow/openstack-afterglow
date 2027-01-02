import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
import { ApiError } from '$lib/api/errors';
import { dialogState } from '$lib/stores/confirm.svelte';
import { initLocale } from '$lib/i18n/runtime.svelte';
import type { User } from '$lib/types/common';
import ko from '$lib/i18n/messages/ko/admin-identity.json';
import en from '$lib/i18n/messages/en/admin-identity.json';
import ja from '$lib/i18n/messages/ja/admin-identity.json';
import zhCN from '$lib/i18n/messages/zh-CN/admin-identity.json';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: mocks, ApiError }));
vi.mock('$lib/api/domains', () => ({
	domainPath: (path: string, domainId: string) => `${path}?domain_id=${domainId}`,
	domainsApi: { managers: async () => ({ items: [], roles: [] }) },
}));

import AdminUserEditModal from '../AdminUserEditModal.svelte';

const alice: User = {
	id: 'a718fbcb-a609-4d3a-986a-9e7d50840b69', name: 'Alice', email: 'alice@example.test',
	enabled: true, domain_id: 'default', default_project_id: null, created_at: null,
};
const bob: User = { ...alice, id: '8b82239e-a0cc-46a3-981f-bfa0e38d5591', name: 'Bob', email: 'bob@example.test' };
const projectId = '91d59d82-5a67-4a45-97a0-2eb58890345c';
const longRole = 'compute_instance_admin_with_an_unbroken_role_name_for_wrapping';
const permissions = {
	items: [
		{ scope_type: 'project', scope_id: projectId, scope_name: 'Research project with a long readable name', roles: [
			{ id: 'role-reader', name: 'reader' }, { id: 'role-compute', name: longRole },
		] },
		{ scope_type: 'project', scope_id: 'a546c3eb-a2ee-440b-8504-90c116842d70', scope_name: 'Deployment', roles: [
			{ id: 'role-member', name: 'member' },
		] },
		{ scope_type: 'domain', scope_id: 'default', scope_name: 'Default', roles: [{ id: 'role-domain', name: 'domain_admin' }] },
		{ scope_type: 'system', scope_id: 'all', scope_name: 'all', roles: [{ id: 'role-system', name: 'system_admin' }] },
	],
	count: 4,
};
const session = {
	jti: 'session-a', origin_ip: '192.0.2.20', last_ip: '192.0.2.21', last_seen: 1780740000,
	blacklisted: false, device_type: 'desktop', os: 'macOS', auth_method: 'password', exp: 1780743600,
};
const sessionResponse = { sessions: [session, { ...session, jti: 'session-blocked', origin_ip: '192.0.2.22', blacklisted: true }], count: 2 };
const emptyPermissions = { items: [], count: 0 };
const emptySessions = { sessions: [], count: 0 };

function deferred<T>() {
	let resolve!: (value: T) => void;
	let reject!: (error: Error) => void;
	const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
	return { promise, resolve, reject };
}

function renderModal(user: User | null = alice, onUpdate = vi.fn().mockResolvedValue(true)) {
	return { ...render(AdminUserEditModal, { user, domainId: 'default', onUpdate }), onUpdate };
}
function permissionSection() {
	return screen.getByRole('region', { name: '프로젝트 및 범위별 역할' });
}
function sessionSection() {
	return screen.getByRole('region', { name: '활성 세션' });
}

beforeEach(() => {
	vi.resetAllMocks();
	initLocale('ko');
	auth.set({
		token: 'admin-token', accessExpiresAt: null, userId: 'admin', username: 'admin',
		projectId: 'admin-project', projectName: 'Admin', availableProjects: [], roles: ['admin'],
		isSystemAdmin: true, federated: false, domainId: 'default', domainName: 'Default', isDomainManager: false,
	});
	authReady.set(true); logoutInProgress.set(false); projectSwitching.set(false);
	mocks.get.mockImplementation((path: string) => {
		if (path.endsWith('/second-factor')) return Promise.reject(new ApiError(403, '', 'second_factor_disabled'));
		if (path.includes('/permissions?domain_id=default')) return Promise.resolve(permissions);
		if (path.includes('/sessions?domain_id=default')) return Promise.resolve(sessionResponse);
		throw new Error(`Unexpected GET ${path}`);
	});
	mocks.post.mockResolvedValue({ revoked_count: 2 });
});
afterEach(() => {
	cleanup();
	initLocale('ko');
});

describe('AdminUserEditModal permissions and sessions', () => {
	it('renders full scope names and IDs, effective role chips, and sessions using the fixed API contract', async () => {
		renderModal();
		await screen.findByText(longRole);
		const grants = within(permissionSection());
		expect(grants.getByText(permissions.items[0].scope_name)).toBeTruthy();
		expect(grants.getByText(`ID: ${projectId}`)).toBeTruthy();
		expect(grants.getByText('ID: a546c3eb-a2ee-440b-8504-90c116842d70')).toBeTruthy();
		expect(grants.getByText('ID: default')).toBeTruthy();
		expect(grants.getByText('ID: all')).toBeTruthy();
		const roles = grants.getByRole('list', { name: `${permissions.items[0].scope_name}의 역할` });
		expect(within(roles).getAllByRole('listitem').map((row) => row.textContent?.trim())).toEqual(['reader', longRole]);
		expect(grants.getByText('member')).toBeTruthy();
		expect(grants.getByText('domain_admin')).toBeTruthy();
		expect(grants.getByText('system_admin')).toBeTruthy();
		expect(within(sessionSection()).getByText('192.0.2.20')).toBeTruthy();
		expect(within(sessionSection()).getAllByText('macOS · desktop')).toHaveLength(2);
		expect(within(sessionSection()).getByText('차단')).toBeTruthy();
		expect(mocks.get).toHaveBeenCalledWith(`/api/v1/admin/users/${alice.id}/permissions?domain_id=default`, 'admin-token', 'admin-project');
		expect(mocks.get).toHaveBeenCalledWith(`/api/v1/admin/users/${alice.id}/sessions?domain_id=default`, 'admin-token', 'admin-project');
		expect(mocks.get.mock.calls.filter(([path]) => !path.endsWith('/second-factor'))).toHaveLength(2);
	});

	it('drops pending foreign-domain sessions and roles when the selected domain changes', async () => {
		const oldGrants = deferred<typeof permissions>();
		const oldSessions = deferred<typeof sessionResponse>();
		mocks.get.mockImplementation((path: string) => path.includes('/permissions?domain_id=default') ? oldGrants.promise : oldSessions.promise);
		const view = renderModal();
		mocks.get.mockResolvedValue(emptyPermissions);
		await view.rerender({ user: null, domainId: 'tenant-b', onUpdate: view.onUpdate });
		oldGrants.resolve(permissions);
		oldSessions.resolve(sessionResponse);
		await tick();
		expect(screen.queryByRole('dialog')).toBeNull();
		expect(screen.queryByText(longRole)).toBeNull();
		expect(screen.queryByText('192.0.2.20')).toBeNull();
		expect(mocks.get.mock.calls.filter(([path]) => !path.endsWith('/second-factor'))).toHaveLength(2);
	});

	it('keeps each lookup loading independently without showing an empty or zero-grant result', async () => {
		const grants = deferred<typeof permissions>();
		const sessions = deferred<typeof sessionResponse>();
		mocks.get.mockImplementation((path: string) => path.endsWith('/second-factor') ? Promise.reject(new ApiError(403, '', 'second_factor_disabled')) : path.includes('/permissions?domain_id=default') ? grants.promise : sessions.promise);
		renderModal();
		expect(permissionSection().getAttribute('aria-busy')).toBe('true');
		expect(within(permissionSection()).getByRole('status').textContent).toContain('사용자 역할을 불러오는 중...');
		expect(within(sessionSection()).getByRole('status').textContent).toContain('로딩...');
		expect(screen.queryByText('할당된 유효 역할이 없습니다.')).toBeNull();
		expect(screen.queryByText('활성 세션 없음')).toBeNull();
		sessions.resolve(sessionResponse);
		await screen.findByText('192.0.2.20');
		expect(permissionSection().getAttribute('aria-busy')).toBe('true');
		expect(sessionSection().getAttribute('aria-busy')).toBe('false');
		grants.resolve(permissions);
		await screen.findByText(longRole);
		expect(permissionSection().getAttribute('aria-busy')).toBe('false');
	});

	it('renders empty grants and sessions only after successful empty responses', async () => {
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.includes('/permissions?domain_id=default') ? emptyPermissions : emptySessions));
		renderModal();
		await screen.findByText('할당된 유효 역할이 없습니다.');
		expect(within(sessionSection()).getByText('활성 세션 없음')).toBeTruthy();
		expect(screen.queryByRole('alert')).toBeNull();
		expect(screen.queryByRole('button', { name: '역할 다시 조회' })).toBeNull();
	});

	it.each([
		[new Error('network unavailable'), '사용자 역할을 조회하지 못했습니다.'],
		[new ApiError(503, 'Identity unavailable'), '사용자 역할을 조회하지 못했습니다.'],
		[new ApiError(401, 'Unauthorized'), '사용자 역할을 조회할 권한이 없습니다.'],
		[new ApiError(403, 'Forbidden'), '사용자 역할을 조회할 권한이 없습니다.'],
	])('distinguishes permission lookup failure from no grants and retries only permissions (%s)', async (failure, message) => {
		const retry = deferred<typeof permissions>();
		let attempt = 0;
		mocks.get.mockImplementation((path: string) => {
			if (path.includes('/sessions?domain_id=default')) return Promise.resolve(sessionResponse);
			return attempt++ === 0 ? Promise.reject(failure) : retry.promise;
		});
		renderModal();
		await screen.findByRole('alert');
		expect(within(permissionSection()).getByRole('alert').textContent).toContain(message);
		expect(screen.queryByText('할당된 유효 역할이 없습니다.')).toBeNull();
		expect(within(sessionSection()).getByText('192.0.2.20')).toBeTruthy();
		const name = screen.getByLabelText('이름') as HTMLInputElement;
		await fireEvent.input(name, { target: { value: 'Unsaved Alice' } });
		await fireEvent.click(screen.getByRole('button', { name: '역할 다시 조회' }));
		expect(within(permissionSection()).getByRole('status')).toBeTruthy();
		expect(within(permissionSection()).queryByRole('alert')).toBeNull();
		expect(screen.queryByText('할당된 유효 역할이 없습니다.')).toBeNull();
		retry.resolve(permissions);
		await screen.findByText(longRole);
		expect(name.value).toBe('Unsaved Alice');
		expect(mocks.get.mock.calls.filter(([path]) => path.includes('/sessions?domain_id=default'))).toHaveLength(1);
		expect(mocks.get.mock.calls.filter(([path]) => path.includes('/permissions?domain_id=default'))).toHaveLength(2);
	});

	it('supports permission rendering during a failed session lookup and independently retries sessions', async () => {
		const retry = deferred<typeof sessionResponse>();
		let attempt = 0;
		mocks.get.mockImplementation((path: string) => {
			if (path.includes('/permissions?domain_id=default')) return Promise.resolve(permissions);
			return attempt++ === 0 ? Promise.reject(new ApiError(403, 'Forbidden')) : retry.promise;
		});
		renderModal();
		await screen.findByText(longRole);
		expect(within(sessionSection()).getByRole('alert').textContent).toContain('Forbidden');
		expect(within(sessionSection()).queryByText('활성 세션 없음')).toBeNull();
		expect(within(sessionSection()).queryByText('0개')).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: '세션 다시 조회' }));
		expect(within(sessionSection()).getByRole('status')).toBeTruthy();
		expect(within(permissionSection()).getByText(longRole)).toBeTruthy();
		retry.resolve(sessionResponse);
		await screen.findByText('192.0.2.20');
		expect(mocks.get.mock.calls.filter(([path]) => path.includes('/permissions?domain_id=default'))).toHaveLength(1);
	});

	it('clears loaded roles and sessions immediately when changing the selected user', async () => {
		const view = renderModal();
		await screen.findByText(longRole);
		const grants = deferred<typeof emptyPermissions>();
		const sessions = deferred<typeof emptySessions>();
		mocks.get.mockImplementation((path: string) => path.endsWith('/second-factor') ? Promise.reject(new ApiError(403, '', 'second_factor_disabled')) : path.includes('/permissions?domain_id=default') ? grants.promise : sessions.promise);
		await view.rerender({ user: bob, domainId: 'default', onUpdate: view.onUpdate });
		expect(screen.queryByText(longRole)).toBeNull();
		expect(screen.queryByText(`ID: ${projectId}`)).toBeNull();
		expect(screen.queryByText('192.0.2.20')).toBeNull();
		expect((screen.getByLabelText('이름') as HTMLInputElement).value).toBe('Bob');
		expect(mocks.get).toHaveBeenCalledWith(`/api/v1/admin/users/${bob.id}/permissions?domain_id=default`, 'admin-token', 'admin-project');
		expect(permissionSection().getAttribute('aria-busy')).toBe('true');
		expect(sessionSection().getAttribute('aria-busy')).toBe('true');
		expect(screen.queryByText('할당된 유효 역할이 없습니다.')).toBeNull();
		grants.resolve(emptyPermissions);
		sessions.resolve(emptySessions);
		await screen.findByText('할당된 유효 역할이 없습니다.');
	});

	it.each(['resolve', 'reject'] as const)('ignores late previous-user permission and session replies (%s)', async (outcome) => {
		const oldGrants = deferred<typeof permissions>();
		const oldSessions = deferred<typeof sessionResponse>();
		const nextGrants = deferred<typeof emptyPermissions>();
		const nextSessions = deferred<typeof emptySessions>();
		mocks.get.mockImplementation((path: string) => {
			const old = path.includes(alice.id);
			return path.includes('/permissions?domain_id=default') ? (old ? oldGrants.promise : nextGrants.promise) : (old ? oldSessions.promise : nextSessions.promise);
		});
		const view = renderModal();
		await view.rerender({ user: bob, domainId: 'default', onUpdate: view.onUpdate });
		if (outcome === 'resolve') {
			oldGrants.resolve(permissions);
			oldSessions.resolve(sessionResponse);
		} else {
			oldGrants.reject(new ApiError(403, 'Forbidden'));
			oldSessions.reject(new Error('late failure'));
		}
		await tick();
		expect(screen.queryByText(longRole)).toBeNull();
		expect(screen.queryByText('192.0.2.20')).toBeNull();
		expect(screen.queryByRole('alert')).toBeNull();
		expect(permissionSection().getAttribute('aria-busy')).toBe('true');
		expect(sessionSection().getAttribute('aria-busy')).toBe('true');
		expect(screen.queryByText('할당된 유효 역할이 없습니다.')).toBeNull();
		nextGrants.resolve(emptyPermissions);
		nextSessions.resolve(emptySessions);
		await screen.findByText('할당된 유효 역할이 없습니다.');
		expect(within(sessionSection()).getByText('활성 세션 없음')).toBeTruthy();
	});

	it('ignores old replies after close and reopening the same user', async () => {
		const oldGrants = deferred<typeof permissions>();
		const oldSessions = deferred<typeof sessionResponse>();
		mocks.get.mockImplementation((path: string) => path.includes('/permissions?domain_id=default') ? oldGrants.promise : oldSessions.promise);
		const view = renderModal();
		await view.rerender({ user: null, domainId: 'default', onUpdate: view.onUpdate });
		expect(screen.queryByRole('dialog')).toBeNull();
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.includes('/permissions?domain_id=default') ? emptyPermissions : emptySessions));
		await view.rerender({ user: alice, domainId: 'default', onUpdate: view.onUpdate });
		await screen.findByText('할당된 유효 역할이 없습니다.');
		oldGrants.resolve(permissions);
		oldSessions.resolve(sessionResponse);
		await tick();
		expect(screen.queryByText(longRole)).toBeNull();
		expect(screen.queryByText('192.0.2.20')).toBeNull();
		expect(within(permissionSection()).getByText('할당된 유효 역할이 없습니다.')).toBeTruthy();
	});

	it('keeps update and revoke controls working while permissions fail', async () => {
		mocks.get.mockImplementation((path: string) => path.includes('/permissions?domain_id=default') ? Promise.reject(new ApiError(403, 'Forbidden')) : Promise.resolve(sessionResponse));
		const onUpdate = vi.fn().mockResolvedValue('Update refused');
		renderModal(alice, onUpdate);
		await screen.findByRole('alert');
		await fireEvent.click(screen.getByRole('button', { name: '전체 세션 강제 폐기 (Keystone 직접 폐기 포함)' }));
		await fireEvent.click(screen.getByRole('button', { name: '확인' }));
		await screen.findByText('세션 2개가 폐기되었습니다.');
		expect(mocks.post).toHaveBeenCalledWith(`/api/v1/admin/users/${alice.id}/revoke-sessions?domain_id=default`, {}, 'admin-token', 'admin-project');
		await fireEvent.input(screen.getByLabelText('이름'), { target: { value: 'Alice updated' } });
		await fireEvent.click(screen.getByRole('button', { name: '수정' }));
		await screen.findByText('Update refused');
		expect(onUpdate).toHaveBeenCalledWith(alice.id, { name: 'Alice updated', email: alice.email, password: '', enabled: true });
		onUpdate.mockResolvedValueOnce(true);
		await fireEvent.click(screen.getByRole('button', { name: '수정' }));
		await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
	});

	it('preserves initial focus, keyboard trapping, Escape dismissal and opener focus', async () => {
		const opener = document.createElement('button');
		opener.textContent = 'Open user';
		document.body.append(opener);
		opener.focus();
		try {
			renderModal();
			const dialog = screen.getByRole('dialog', { name: '사용자 수정' });
			const name = screen.getByLabelText('이름');
			await waitFor(() => expect(document.activeElement).toBe(name));
			const update = screen.getByRole('button', { name: '수정' });
			update.focus();
			await fireEvent.keyDown(dialog, { key: 'Tab' });
			expect(document.activeElement).toBe(name);
			await fireEvent.keyDown(dialog, { key: 'Tab', shiftKey: true });
			expect(document.activeElement).toBe(update);
			await fireEvent.keyDown(dialog, { key: 'Escape' });
			await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
			await waitFor(() => expect(document.activeElement).toBe(opener));
		} finally {
			opener.remove();
		}
	});


	it.each([
		['ko', '프로젝트 및 범위별 역할', '활성 세션', 'ID: '],
		['en', 'Roles by project and scope', 'Active sessions', 'ID: '],
		['ja', 'プロジェクト・スコープ別のロール', 'アクティブなセッション', 'ID：'],
		['zh-CN', '按项目和范围显示角色', '活跃会话', 'ID：'],
	] as const)('preserves native permission identities in each locale (%s)', async (locale, heading, sessionsHeading, idPrefix) => {
		initLocale(locale);
		renderModal();
		await screen.findByText(longRole);
		const section = within(screen.getByRole('region', { name: heading }));
		expect(screen.getByRole('region', { name: sessionsHeading })).toBeTruthy();
		expect(section.getByText(permissions.items[0].scope_name)).toBeTruthy();
		expect(section.getByText(`${idPrefix}${projectId}`)).toBeTruthy();
		expect(section.getByText('system_admin')).toBeTruthy();
	});

	it.each([['ko', ko], ['en', en], ['ja', ja], ['zh-CN', zhCN]] as const)(
		'renders localized loading, denial, retry and empty states (%s)', async (locale, messages) => {
			initLocale(locale);
			const grants = deferred<typeof emptyPermissions>();
			const sessions = deferred<typeof emptySessions>();
			mocks.get.mockImplementation((path: string) => path.endsWith('/second-factor') ? Promise.reject(new ApiError(403, '', 'second_factor_disabled')) : path.includes('/permissions?domain_id=default') ? grants.promise : sessions.promise);
			renderModal();
			expect(screen.getByText(messages['userEdit.permissionsLoading'])).toBeTruthy();
			expect(screen.getByText(messages['userEdit.loading'])).toBeTruthy();
			grants.reject(new ApiError(403, 'Forbidden'));
			sessions.reject(new Error('unavailable'));
			await screen.findByText(messages['userEdit.permissionsUnauthorized']);
			expect(screen.getByText(messages['userEdit.sessionsFailed'])).toBeTruthy();
			expect(screen.queryByText(messages['userEdit.noPermissions'])).toBeNull();
			expect(screen.queryByText(messages['userEdit.noSessions'])).toBeNull();
			mocks.get.mockImplementation((path: string) => Promise.resolve(path.includes('/permissions?domain_id=default') ? emptyPermissions : emptySessions));
			await fireEvent.click(screen.getByRole('button', { name: messages['userEdit.retryPermissions'] }));
			await screen.findByText(messages['userEdit.noPermissions']);
			expect(screen.getByText(messages['userEdit.sessionsFailed'])).toBeTruthy();
			await fireEvent.click(screen.getByRole('button', { name: messages['userEdit.retrySessions'] }));
			await screen.findByText(messages['userEdit.noSessions']);
			expect(screen.queryByRole('alert')).toBeNull();
		},
	);
});

describe('explicit administrator randomized password email', () => {
	const action = '난수 비밀번호 재설정 및 메일 전송';
	async function confirmReset() {
		await fireEvent.click(await screen.findByRole('button', { name: action }));
		await fireEvent.click(screen.getByRole('button', { name: action }));
	}
	it('confirms immutable target and registered mailbox, dispatches once with an empty body, and keeps credentials out of the UI', async () => {
		const pending = deferred<{ status: string; delivered: boolean }>(); mocks.post.mockReturnValue(pending.promise);
		const view = renderModal();
		await fireEvent.input(screen.getByLabelText('이메일'), { target: { value: 'unsaved@example.test' } });
		await fireEvent.click(await screen.findByRole('button', { name: action }));
		expect(screen.getByText(`대상: Alice · UUID: ${alice.id} · 현재 등록 이메일: alice@example.test`)).toBeTruthy();
		const confirm = screen.getByRole('button', { name: action });
		await fireEvent.click(confirm); await fireEvent.click(confirm);
		expect(mocks.post).toHaveBeenCalledOnce();
		expect(mocks.post).toHaveBeenCalledWith(`/api/v1/admin/users/${alice.id}/password/reset-email?domain_id=default`, {}, 'admin-token', 'admin-project', { cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false });
		await fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
		expect(screen.getByRole('dialog')).toBeTruthy();
		pending.resolve({ status: 'changed', delivered: true });
		expect(await screen.findByText('비밀번호를 변경하고 등록된 이메일로 전달했습니다. 사용자에게 즉시 변경하도록 안내하세요.')).toBeTruthy();
		expect(view.onUpdate).not.toHaveBeenCalled();
		expect(screen.queryByRole('button', { name: action })).toBeNull();
		expect((screen.getByPlaceholderText('변경하지 않으면 비워두세요') as HTMLInputElement).value).toBe('');
	});
	it.each([
		['admin_password_reset_email_failed', 503, '비밀번호는 변경되었지만 이메일 전달에 실패했습니다.'],
		['admin_password_reset_sessions_failed', 503, '비밀번호는 변경되었지만 일부 세션을 폐기하지 못했습니다.'],
		['admin_password_reset_outcome_unknown', 502, '비밀번호 변경 결과를 확인할 수 없습니다.'],
		['admin_password_reset_audit_failed', 503, '작업의 감사 기록을 확인하지 못했습니다.'],
	] as const)('distinguishes %s and leaves the dialog open without a repeat action', async (code, status, message) => {
		mocks.post.mockRejectedValue(new ApiError(status, 'private-password-or-error', code));
		renderModal(); await confirmReset();
		expect(await screen.findByText(new RegExp(message.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')))).toBeTruthy();
		expect(screen.getByRole('dialog')).toBeTruthy();
		expect(screen.queryByRole('button', { name: action })).toBeNull();
		expect(document.body.textContent).not.toContain('private-password-or-error');
		expect(mocks.post).toHaveBeenCalledOnce();
	});
	it('does not claim delivery for a malformed success response', async () => {
		mocks.post.mockResolvedValue({ status: 'changed', delivered: false });
		renderModal(); await confirmReset();
		expect(await screen.findByText(/비밀번호 변경 결과를 확인할 수 없습니다/)).toBeTruthy();
		expect(screen.queryByText(/비밀번호를 변경하고 등록된 이메일로 전달했습니다/)).toBeNull();
	});
	it.each(['owner', 'user', 'close'] as const)('drops a stale reset response across %s ABA', async transition => {
		const pending = deferred<{ status: string; delivered: boolean }>(); mocks.post.mockReturnValue(pending.promise);
		const view = renderModal(); await confirmReset();
		if (transition === 'owner') {
			auth.update(state => ({ ...state, userId: 'other-admin' }));
			auth.update(state => ({ ...state, userId: 'admin' }));
			authReady.set(true);
			await tick();
		} else {
			await view.rerender({ user: transition === 'user' ? bob : null, domainId: 'default', onUpdate: view.onUpdate });
			await view.rerender({ user: alice, domainId: 'default', onUpdate: view.onUpdate });
		}
		pending.resolve({ status: 'changed', delivered: true }); await tick();
		expect(screen.queryByText(/비밀번호를 변경하고 등록된 이메일로 전달했습니다/)).toBeNull();
		expect(mocks.post).toHaveBeenCalledOnce();
	});
	it('disables reset for missing registered email without using unsaved form email', async () => {
		renderModal({ ...alice, email: '' });
		await fireEvent.input(screen.getByLabelText('이메일'), { target: { value: 'new@example.test' } });
		expect((screen.getByRole('button', { name: action }) as HTMLButtonElement).disabled).toBe(true);
		expect(mocks.post).not.toHaveBeenCalled();
	});
	it.each(['success', 'email_failed', 'unknown'] as const)('retains a pending reset and its %s outcome across same-session token refresh', async outcome => {
		const pending = deferred<{ status: string; delivered: boolean }>(); mocks.post.mockReturnValue(pending.promise);
		renderModal(); await confirmReset();
		auth.update(state => ({ ...state, token: 'rotated' }));
		// Raw store writes invalidate readiness; model the authoritative refresh continuation.
		authReady.set(true);
		await tick();
		expect(screen.queryByRole('button', { name: action })).toBeNull();
		expect(screen.getByRole('dialog')).toBeTruthy();
		if (outcome === 'success') pending.resolve({ status: 'changed', delivered: true });
		else pending.reject(new ApiError(outcome === 'unknown' ? 502 : 503, 'private-reset-result', outcome === 'unknown' ? 'admin_password_reset_outcome_unknown' : 'admin_password_reset_email_failed'));
		expect(await screen.findByText(outcome === 'success' ? /비밀번호를 변경하고 등록된 이메일로 전달했습니다/ : outcome === 'unknown' ? /비밀번호 변경 결과를 확인할 수 없습니다/ : /비밀번호는 변경되었지만 이메일 전달에 실패했습니다/)).toBeTruthy();
		expect(screen.queryByRole('button', { name: action })).toBeNull();
		expect(mocks.post).toHaveBeenCalledOnce();
		if (outcome === 'success') await waitFor(() => expect(mocks.get).toHaveBeenCalledWith(`/api/v1/admin/users/${alice.id}/sessions?domain_id=default`, 'rotated', 'admin-project'));
	});
	it.each([
		['ko', '난수 비밀번호 재설정 및 메일 전송', '비밀번호를 변경하고 등록된 이메일로 전달했습니다. 사용자에게 즉시 변경하도록 안내하세요.'],
		['en', 'Reset randomized password and email it', 'Password changed and delivered to the registered email. Advise the user to change it immediately.'],
		['ja', 'ランダムパスワードに再設定してメール送信', 'パスワードを変更し、登録メールに配信しました。すぐに変更するよう案内してください。'],
		['zh-CN', '重置随机密码并发送邮件', '密码已修改并发送到注册邮箱。请提醒用户立即修改。'],
		['sw', 'Weka upya nenosiri la nasibu na ulitume kwa barua pepe', 'Nenosiri limebadilishwa na kuwasilishwa kwa barua pepe iliyosajiliwa. Mshauri mtumiaji alibadilishe mara moja.'],
		['nb', 'Tilbakestill til tilfeldig passord og send det på e-post', 'Passordet er endret og levert til registrert e-post. Be brukeren endre det umiddelbart.'],
		['ms', 'Tetapkan semula kata laluan rawak dan e-melkannya', 'Kata laluan telah ditukar dan dihantar ke e-mel berdaftar. Nasihatkan pengguna menukarnya segera.'],
		['vi', 'Đặt lại mật khẩu ngẫu nhiên và gửi email', 'Đã đổi mật khẩu và gửi đến email đã đăng ký. Hãy nhắc người dùng đổi ngay.'],
		['bn', 'এলোমেলো পাসওয়ার্ড পুনরায় সেট করে ইমেইল পাঠান', 'পাসওয়ার্ড পরিবর্তন করে নিবন্ধিত ইমেইলে পাঠানো হয়েছে। ব্যবহারকারীকে অবিলম্বে পরিবর্তন করতে বলুন।'],
	] as const)('renders localized reset confirmation and real success state (%s)', async (locale, label, success) => {
		initLocale(locale); mocks.post.mockResolvedValue({ status: 'changed', delivered: true }); renderModal();
		await fireEvent.click(await screen.findByRole('button', { name: label }));
		expect(screen.getByText(text => text.includes(alice.id) && text.includes(alice.email!))).toBeTruthy();
		await fireEvent.click(screen.getByRole('button', { name: label }));
		expect(await screen.findByText(success)).toBeTruthy();
		expect(mocks.post).toHaveBeenCalledOnce();
	});
});

it('disables identity, enabled, password, session and domain-role mutations for a marked system account', async () => {
	const { onUpdate } = renderModal({ ...alice, system_account: { kind: 'auto_backup' } });
	await screen.findByText(longRole);
	expect(screen.getByText('자동 백업용 시스템 계정')).toBeTruthy();
	expect(screen.getByLabelText('이름').closest('fieldset')).toMatchObject({ disabled: true });
	expect(screen.getByRole('button', { name: '수정' })).toMatchObject({ disabled: true });
	expect(screen.getByRole('button', { name: '난수 비밀번호 재설정 및 메일 전송' })).toMatchObject({ disabled: true });
	await fireEvent.click(screen.getByRole('button', { name: '수정' }));
	expect(onUpdate).not.toHaveBeenCalled();
	expect(mocks.post).not.toHaveBeenCalled();
});

describe('administrator second-factor controls', () => {
	const path = `/api/v1/admin/users/${alice.id}/second-factor`;
	const status = { state: 'active', required: false, ready: true, enforced: true, operator_rules: false, stray_credentials: 0, recovery_codes_remaining: 3 };
	it('confirms before resetting only the displayed user, then shows the new status', async () => {
		initLocale('en');
		const original = mocks.get.getMockImplementation()!;
		let state = status;
		mocks.get.mockImplementation((url: string) => url === path ? Promise.resolve(state) : original(url));
		mocks.post.mockImplementation(() => { state = { ...status, state: 'none', enforced: false, recovery_codes_remaining: 0 }; return Promise.resolve({ state: 'none' }); });
		renderModal();
		const trigger = await screen.findByRole('button', { name: 'Reset two-factor authentication' });
		expect(screen.getByText('Recovery codes left: 3')).toBeTruthy();
		await fireEvent.click(trigger);
		expect(dialogState.message).toMatch(/end all their sessions/);
		dialogState.reject(); await tick();
		expect(mocks.post).not.toHaveBeenCalled();
		await fireEvent.click(trigger);
		dialogState.accept();
		expect(await screen.findByText('Not enrolled')).toBeTruthy();
		expect(mocks.post).toHaveBeenCalledWith(`${path}/reset?domain_id=default`, {}, 'admin-token', undefined, expect.objectContaining({ replayOnUnauthorized: false }));
		expect(screen.queryByRole('button', { name: 'Reset two-factor authentication' })).toBeNull();
	});
	it('omits status and reset when the API disables the feature', async () => {
		initLocale('en');
		renderModal();
		await waitFor(() => expect(mocks.get.mock.calls.some(([url]) => url === path)).toBe(true));
		expect(screen.queryByRole('region', { name: 'Two-factor authentication' })).toBeNull();
		expect(screen.queryByRole('button', { name: 'Reset two-factor authentication' })).toBeNull();
	});
});
