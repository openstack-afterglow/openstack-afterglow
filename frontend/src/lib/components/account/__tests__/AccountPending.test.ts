import { fireEvent, render, screen, waitFor, cleanup } from '@testing-library/svelte';
import { get, writable, type Writable } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { api, confirmDialog } = vi.hoisted(() => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() },
	confirmDialog: vi.fn(),
}));
vi.mock('$lib/api/client', () => ({ api, ApiError: class ApiError extends Error {
	constructor(public status: number, message: string, public code?: string) { super(message); }
} }));
vi.mock('$app/stores', () => ({ page: writable({ data: { mockup: { active: false } } }) }));
vi.mock('$app/navigation', () => ({ goto: vi.fn().mockResolvedValue(undefined) }));
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'token', projectId: 'project', userId: 'me', federated: false, domainId: 'domain-1', domainName: 'Domain', isDomainManager: false }),
	authReady: writable(true), projectSwitching: writable(false), logoutInProgress: writable(false), setAuth: vi.fn(), clearAuth: vi.fn(),
	canManageDomain: writable(false),
}));
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog }));
vi.mock('$lib/stores/servicePermissions', () => ({
	canManageProject: writable(true), projectPermissions: writable({ permissions: { is_owner: true }, loading: false, error: '' }), refreshProjectPermissions: vi.fn(),
}));
vi.mock('$lib/stores/cloudShell.svelte', () => ({ cloudShell: { close: vi.fn().mockResolvedValue(undefined) } }));
vi.mock('$lib/stores/toast', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

import ProfileSection from '../ProfileSection.svelte';
import PasswordSection from '../PasswordSection.svelte';
import KeypairsSection from '../KeypairsSection.svelte';
import ProjectsSection from '../ProjectsSection.svelte';
import ProjectSettingsSection from '../ProjectSettingsSection.svelte';
import CreateProjectModal from '../../projects/CreateProjectModal.svelte';
import { ApiError } from '$lib/api/client';
import { auth, authReady, canManageDomain, clearAuth, logoutInProgress } from '$lib/stores/auth';
import { projectPermissions } from '$lib/stores/servicePermissions';
import { goto } from '$app/navigation';
import { toast } from '$lib/stores/toast';
import { cloudShell } from '$lib/stores/cloudShell.svelte';
import type { PermissionState } from '$lib/stores/servicePermissions';
const permissionFixture = projectPermissions as Writable<PermissionState>;

function deferred<T>() {
	let resolve!: (value: T) => void;
	let reject!: (reason: Error) => void;
	const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
	return { promise, resolve, reject };
}

function authorityFixture(path: string) {
	if (path.endsWith('/eligible-users')) return [{ id: 'joined-user', name: 'Joined user', email: 'joined@example.com', domain_id: 'foreign-home', enabled: true }];
	if (path.endsWith('/ownership')) return { project_id: path.split('/').at(-2), owner_user_id: 'me', status: 'unique', owners: [{ user_id: 'me', name: 'Owner', source: 'direct' }], can_transfer: false, can_delete: false, transfer_operation: null };
	return undefined;
}

afterEach(cleanup);
beforeEach(() => {
	vi.resetAllMocks();
	api.get.mockResolvedValue({ mode: 'change' });
	(authReady as Writable<boolean>).set(true); (logoutInProgress as Writable<boolean>).set(false);
	vi.mocked(goto).mockResolvedValue(undefined);
	vi.mocked(cloudShell.close).mockResolvedValue(undefined);
	auth.update((state) => ({ ...state, token: 'token', projectId: 'project', userId: 'me', federated: false, domainId: 'domain-1', domainName: 'Domain', isDomainManager: false }));
	(canManageDomain as Writable<boolean>).set(false);
	permissionFixture.set({ permissions: { is_owner: true, is_manager: true, can_write: true, service_permissions: {} }, loading: false, error: '' });
	confirmDialog.mockResolvedValue(true);
});

describe('account controls follow real pending work', () => {
	it('disables keypair creation while pending and allows retry after failure', async () => {
		api.get.mockResolvedValue([]);
		const pending = deferred<unknown>();
		api.post.mockReturnValue(pending.promise);
		render(KeypairsSection);
		await fireEvent.click(screen.getByRole('button', { name: '+ 키페어 생성' }));
		await fireEvent.input(screen.getByPlaceholderText('my-keypair'), { target: { value: 'new-key' } });
		const create = screen.getByRole('button', { name: '생성' }) as HTMLButtonElement;
		expect(create.classList.contains('text-action-on-warm')).toBe(true);
		await fireEvent.click(create);
		expect(create.disabled).toBe(true);
		pending.reject(new Error('failed'));
		await waitFor(() => expect(create.disabled).toBe(false));
		expect((screen.getByPlaceholderText('my-keypair') as HTMLInputElement).value).toBe('new-key');
		api.post.mockResolvedValueOnce({ name: 'new-key' });
		await fireEvent.click(create);
		await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
	});


	it('re-enables profile saving after a rejected update without losing edits', async () => {
		api.get.mockResolvedValue({ id: 'me', name: 'Original', email: '', description: '' });
		const pending = deferred<unknown>();
		api.patch.mockReturnValue(pending.promise);
		render(ProfileSection);
		const name = await screen.findByLabelText('이름 (닉네임)') as HTMLInputElement;
		await fireEvent.input(name, { target: { value: 'Changed' } });
		const save = screen.getByRole('button', { name: '저장' }) as HTMLButtonElement;
		await fireEvent.click(save);
		expect(save.disabled).toBe(true);
		pending.reject(new Error('failed'));
		await waitFor(() => expect(save.disabled).toBe(false));
		expect(name.value).toBe('Changed');
	});

	it('begins verified email change with current-password proof without PATCHing the email', async () => {
		api.get.mockResolvedValue({ id: 'me', name: 'Original', email: 'old@example.com', description: '' });
		api.post.mockResolvedValue({ accepted: true });
		render(ProfileSection);
		await fireEvent.input(await screen.findByLabelText(/^새 이메일/), { target: { value: 'new@example.com' } });
		const password = screen.getByLabelText(/^현재 비밀번호/) as HTMLInputElement;
		await fireEvent.input(password, { target: { value: 'original-password' } });
		await fireEvent.click(screen.getByRole('button', { name: '이메일 변경 확인 요청' }));
		await waitFor(() => expect(api.post).toHaveBeenCalledWith('/api/v1/auth/email/changes', { email: 'new@example.com', current_password: 'original-password' }, 'token', undefined, { suppressAuthRedirect: true, cache: 'no-store', replayOnUnauthorized: false }));
		expect(password.value).toBe('');
		expect(api.patch).not.toHaveBeenCalled();
		expect(await screen.findByText('새 이메일로 확인 링크를 보냈습니다. 받은편지함에서 승인하세요. 아직 계정 이메일은 변경되지 않았습니다.')).toBeTruthy();
		expect(screen.getByText('이메일: old@example.com')).toBeTruthy();
	});

	it('discards email-change confirmation across same-tick verification loss and clears the password', async () => {
		api.get.mockResolvedValue({ id: 'me', name: 'Original', email: 'old@example.com', description: '' });
		const pending = deferred<unknown>(); api.post.mockReturnValue(pending.promise);
		render(ProfileSection);
		await fireEvent.input(await screen.findByLabelText(/^새 이메일/), { target: { value: 'new@example.com' } });
		const password = screen.getByLabelText(/^현재 비밀번호/) as HTMLInputElement;
		await fireEvent.input(password, { target: { value: 'original-password' } });
		await fireEvent.click(screen.getByRole('button', { name: '이메일 변경 확인 요청' }));
		(authReady as Writable<boolean>).set(false); (authReady as Writable<boolean>).set(true);
		pending.resolve({ accepted: true });
		await waitFor(() => expect(password.value).toBe(''));
		expect(screen.queryByText('새 이메일로 확인 링크를 보냈습니다. 받은편지함에서 승인하세요. 아직 계정 이메일은 변경되지 않았습니다.')).toBeNull();
	});

	it('clears passwords, avoids replay, and asks for fresh login on successful change', async () => {
		const pending = deferred<unknown>();
		api.post.mockReturnValue(pending.promise);
		render(PasswordSection);
		const change = await screen.findByRole('button', { name: '패스워드 변경' }) as HTMLButtonElement;
		await fireEvent.click(change);
		expect(change.disabled).toBe(false);
		expect(api.post).not.toHaveBeenCalled();
		const currentPassword = screen.getByLabelText('현재 패스워드') as HTMLInputElement;
		const newPassword = screen.getByLabelText('새 패스워드') as HTMLInputElement;
		const confirmation = screen.getByLabelText('새 패스워드 확인') as HTMLInputElement;
		await fireEvent.input(currentPassword, { target: { value: 'current-password' } });
		await fireEvent.input(newPassword, { target: { value: 'new-password' } });
		await fireEvent.input(confirmation, { target: { value: 'new-password' } });
		await fireEvent.click(change);
		expect(change.disabled).toBe(true);
		expect(api.post).toHaveBeenCalledWith('/api/v1/profile/password', { current_password: 'current-password', new_password: 'new-password' }, 'token', 'project', { cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false });
		pending.resolve({ status: 'changed' });
		await waitFor(() => expect(clearAuth).toHaveBeenCalledOnce());
		expect(toast.success).toHaveBeenCalledWith('패스워드가 변경되었습니다. 다시 로그인해 주세요.', 0);
		await waitFor(() => expect(goto).toHaveBeenCalledWith('/login', { replaceState: true }));
		expect(currentPassword.value).toBe('');
		expect(newPassword.value).toBe('');
		expect(confirmation.value).toBe('');
	});

	it('keeps the session when the current password is rejected', async () => {
		api.post.mockRejectedValue(new ApiError(401, 'password_current_invalid'));
		render(PasswordSection);
		expect(screen.getByRole('heading', { level: 2, name: '패스워드 변경' }).classList.contains('text-sm')).toBe(true);
		await fireEvent.input(await screen.findByLabelText('현재 패스워드'), { target: { value: 'incorrect' } });
		await fireEvent.input(screen.getByLabelText('새 패스워드'), { target: { value: 'new-password' } });
		await fireEvent.input(screen.getByLabelText('새 패스워드 확인'), { target: { value: 'new-password' } });
		await fireEvent.click(screen.getByRole('button', { name: '패스워드 변경' }));
		expect(await screen.findByText('현재 패스워드가 올바르지 않습니다.')).toBeTruthy();
		expect(screen.getByRole('alert').classList.contains('alert-flat')).toBe(true);
		expect((screen.getByLabelText('현재 패스워드') as HTMLInputElement).value).toBe('');
		expect(get(authReady)).toBe(true);
		expect(clearAuth).not.toHaveBeenCalled();
	});

	it('does not publish an old password result after authority is lost and restored', async () => {
		const pending = deferred<unknown>();
		api.post.mockReturnValue(pending.promise);
		render(PasswordSection);
		await fireEvent.input(await screen.findByLabelText('현재 패스워드'), { target: { value: 'current-password' } });
		await fireEvent.input(screen.getByLabelText('새 패스워드'), { target: { value: 'new-password' } });
		await fireEvent.input(screen.getByLabelText('새 패스워드 확인'), { target: { value: 'new-password' } });
		await fireEvent.click(screen.getByRole('button', { name: '패스워드 변경' }));
		(authReady as Writable<boolean>).set(false); (authReady as Writable<boolean>).set(true);
		pending.resolve({ status: 'changed' });
		await waitFor(() => expect(clearAuth).not.toHaveBeenCalled());
		expect(toast.success).not.toHaveBeenCalled();
		expect((await screen.findByLabelText('새 패스워드') as HTMLInputElement).value).toBe('');
	});

	it('offers an external email-proof request without collecting or creating a password in profile', async () => {
		auth.update(state => ({ ...state, federated: true }));
		api.get.mockResolvedValue({ mode: 'create' });
		const pending = deferred<{ accepted: boolean }>(); api.post.mockReturnValue(pending.promise);
		const { container } = render(PasswordSection);
		const create = await screen.findByRole('button', { name: '패스워드 생성하기' });
		expect(screen.getByText(/다중 인증\(MFA\)이나 계정 비활성화 정책/)).toBeTruthy();
		expect(screen.getByRole('heading', { level: 2, name: '패스워드 생성하기' })).toBeTruthy();
		expect(container.querySelectorAll('.alert:not(.alert-flat)')).toHaveLength(0);
		expect(container.querySelector('input[type="password"]')).toBeNull();
		await fireEvent.click(create); await fireEvent.click(create);
		expect(api.post).toHaveBeenCalledOnce();
		expect(api.post.mock.calls[0]?.[1]).toEqual({});
		expect(container.querySelector('input[type="password"]')).toBeNull();
		expect(screen.queryByText(/아직 패스워드는 생성되지 않았습니다/)).toBeNull();
		pending.resolve({ accepted: true });
		expect(await screen.findByText(/아직 패스워드는 생성되지 않았습니다/)).toBeTruthy();
		expect(clearAuth).not.toHaveBeenCalled();
	});

	it.each(['unavailable', 'malformed'])('does not advertise creation with %s capability', async mode => {
		auth.update(state => ({ ...state, federated: true })); api.get.mockResolvedValue({ mode });
		render(PasswordSection);
		await screen.findByRole('button', { name: '사용 가능 여부 다시 확인' });
		expect(screen.queryByRole('button', { name: '패스워드 생성하기' })).toBeNull();
		expect(api.post).not.toHaveBeenCalled();
	});

	it('does not claim mail delivery on unavailable request and discards old capability across project ABA', async () => {
		auth.update(state => ({ ...state, federated: true })); api.get.mockResolvedValue({ mode: 'create' });
		api.post.mockRejectedValue(new ApiError(503, 'private-configuration'));
		render(PasswordSection);
		await fireEvent.click(await screen.findByRole('button', { name: '패스워드 생성하기' }));
		expect(await screen.findByText(/확인 메일을 보내지 못했습니다/)).toBeTruthy();
		expect(screen.queryByText(/아직 패스워드는 생성되지 않았습니다/)).toBeNull();
		const pending = deferred<{ mode: string }>(); api.get.mockReturnValueOnce(pending.promise);
		api.get.mockResolvedValueOnce({ mode: 'unavailable' });
		auth.update(state => ({ ...state, projectId: 'other-project' }));
		auth.update(state => ({ ...state, projectId: 'project' }));
		await screen.findByRole('button', { name: '사용 가능 여부 다시 확인' });
		pending.resolve({ mode: 'create' }); await pending.promise;
		expect(screen.queryByRole('button', { name: '패스워드 생성하기' })).toBeNull();
		expect(document.body.textContent).not.toContain('private-configuration');
	});

	it('clears existing change secrets and ignores its result across project ABA', async () => {
		const pending = deferred<unknown>(); api.post.mockReturnValue(pending.promise);
		render(PasswordSection);
		await fireEvent.input(await screen.findByLabelText('현재 패스워드'), { target: { value: 'current-secret' } });
		await fireEvent.input(screen.getByLabelText('새 패스워드'), { target: { value: 'new-password' } });
		await fireEvent.input(screen.getByLabelText('새 패스워드 확인'), { target: { value: 'new-password' } });
		await fireEvent.click(screen.getByRole('button', { name: '패스워드 변경' }));
		auth.update(state => ({ ...state, projectId: 'other-project' }));
		auth.update(state => ({ ...state, projectId: 'project' }));
		pending.reject(new ApiError(502, 'unknown', 'password_change_outcome_unknown'));
		expect((await screen.findByLabelText('새 패스워드') as HTMLInputElement).value).toBe('');
		expect(clearAuth).not.toHaveBeenCalled(); expect(toast.error).not.toHaveBeenCalled();
		expect(api.post).toHaveBeenCalledOnce();
	});

	it('does not publish mail confirmation after scope changes while requesting', async () => {
		auth.update(state => ({ ...state, federated: true })); api.get.mockResolvedValue({ mode: 'create' });
		const pending = deferred<{ accepted: boolean }>(); api.post.mockReturnValue(pending.promise);
		render(PasswordSection);
		await fireEvent.click(await screen.findByRole('button', { name: '패스워드 생성하기' }));
		auth.update(state => ({ ...state, projectId: 'other-project' }));
		auth.update(state => ({ ...state, projectId: 'project' }));
		pending.resolve({ accepted: true }); await pending.promise;
		await screen.findByRole('button', { name: '패스워드 생성하기' });
		expect(screen.queryByText(/아직 패스워드는 생성되지 않았습니다/)).toBeNull();
		expect(api.post).toHaveBeenCalledOnce();
	});

	it('explains request throttling without claiming delivery or blaming mail configuration', async () => {
		auth.update(state => ({ ...state, federated: true })); api.get.mockResolvedValue({ mode: 'create' });
		api.post.mockRejectedValue(new ApiError(429, 'limited', 'password_create_rate_limited'));
		render(PasswordSection);
		await fireEvent.click(await screen.findByRole('button', { name: '패스워드 생성하기' }));
		expect(await screen.findByText('확인 메일 요청이 너무 많습니다. 잠시 기다린 뒤 다시 요청하세요.')).toBeTruthy();
		expect(screen.queryByText(/확인 메일을 보내지 못했습니다/)).toBeNull();
		expect(screen.queryByText(/아직 패스워드는 생성되지 않았습니다/)).toBeNull();
		expect(api.post).toHaveBeenCalledOnce();
	});

	it('signs out after an unknown existing-password change without retrying credentials', async () => {
		api.post.mockRejectedValue(new ApiError(502, 'unknown', 'password_change_outcome_unknown'));
		render(PasswordSection);
		const current = await screen.findByLabelText('현재 패스워드') as HTMLInputElement;
		await fireEvent.input(current, { target: { value: 'current-secret' } });
		await fireEvent.input(screen.getByLabelText('새 패스워드'), { target: { value: 'new-password' } });
		await fireEvent.input(screen.getByLabelText('새 패스워드 확인'), { target: { value: 'new-password' } });
		await fireEvent.click(screen.getByRole('button', { name: '패스워드 변경' }));
		await waitFor(() => expect(clearAuth).toHaveBeenCalledOnce());
		expect(current.value).toBe(''); expect(api.post).toHaveBeenCalledOnce();
		expect(toast.success).not.toHaveBeenCalled();
		expect(toast.error).toHaveBeenCalledWith('패스워드 변경 결과를 확인하지 못했습니다. 다시 로그인해 상태를 확인하세요.');
		await waitFor(() => expect(goto).toHaveBeenCalledWith('/login', { replaceState: true }));
	});

	it('requests a link for the signed-in owner without passwords or an editable target and never claims delivery', async () => {
		const pending = deferred<{ accepted: boolean }>(); api.post.mockReturnValue(pending.promise);
		render(PasswordSection);
		const current = await screen.findByLabelText('현재 패스워드') as HTMLInputElement;
		await fireEvent.input(current, { target: { value: 'do-not-send-this-secret' } });
		const forgot = screen.getByRole('button', { name: '비밀번호를 잊으셨나요?' }) as HTMLButtonElement;
		await fireEvent.click(forgot); await fireEvent.click(forgot);
		expect(api.post).toHaveBeenCalledOnce();
		expect(api.post).toHaveBeenCalledWith('/api/v1/profile/password/recovery/request', {}, 'token', 'project', { cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false });
		expect(current.value).toBe(''); expect(forgot.disabled).toBe(true);
		pending.resolve({ accepted: true });
		expect(await screen.findByText(/접수는 실제 발송을 보장하지 않습니다/)).toBeTruthy();
		expect(screen.getByText(/비밀번호 자체는 보내지 않습니다/)).toBeTruthy();
		expect(clearAuth).not.toHaveBeenCalled();
	});

	it('keeps current-password proof usable when native credential state is unknown without claiming absence', async () => {
		api.get.mockResolvedValue({ mode: 'change', reason: 'password_state_unknown' });
		render(PasswordSection);
		expect(await screen.findByLabelText('현재 패스워드')).toBeTruthy();
		expect(screen.getByText(/최초 설정은 관리자가 네이티브 상태 확인 기능을 준비해야 합니다/)).toBeTruthy();
		expect(screen.queryByRole('button', { name: '패스워드 생성하기' })).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: '패스워드 변경' }));
		expect(api.post).not.toHaveBeenCalled();
	});

	it.each(['resolve', 'reject'] as const)('discards recovery results after an owner ABA transition (%s)', async outcome => {
		const pending = deferred<{ accepted: boolean }>(); api.post.mockReturnValue(pending.promise);
		render(PasswordSection);
		await fireEvent.click(await screen.findByRole('button', { name: '비밀번호를 잊으셨나요?' }));
		auth.update(state => ({ ...state, userId: 'other' }));
		auth.update(state => ({ ...state, userId: 'me' }));
		if (outcome === 'resolve') pending.resolve({ accepted: true }); else pending.reject(new Error('private-result'));
		await screen.findByRole('button', { name: '비밀번호를 잊으셨나요?' });
		expect(screen.queryByText(/접수는 실제 발송을 보장하지 않습니다/)).toBeNull();
		expect(screen.queryByText(/복구 링크 요청을 확인하지 못했습니다/)).toBeNull();
		expect(api.post).toHaveBeenCalledOnce();
	});

	it('localizes recovery throttling and does not repeat a failed request automatically', async () => {
		api.post.mockRejectedValue(new ApiError(429, 'private-error'));
		render(PasswordSection);
		await fireEvent.click(await screen.findByRole('button', { name: '비밀번호를 잊으셨나요?' }));
		expect(await screen.findByText('복구 요청이 너무 많습니다. 잠시 기다린 뒤 다시 요청하세요.')).toBeTruthy();
		expect(document.body.textContent).not.toContain('private-error');
		expect(api.post).toHaveBeenCalledOnce();
	});

	it('disables keypair deletion until the request and refresh settle', async () => {
		const pending = deferred<unknown>();
		const refresh = deferred<unknown[]>();
		const keypairRead = vi.fn()
			.mockResolvedValueOnce([{ name: 'ssh-key', fingerprint: 'fp', type: 'ssh' }])
			.mockReturnValueOnce(refresh.promise);
		api.get.mockImplementation((path: string) => path === '/api/v1/keypairs'
			? keypairRead() : Promise.resolve({ keypair_name: null }));
		api.delete.mockReturnValue(pending.promise);
		const { container } = render(KeypairsSection);
		const remove = await screen.findByRole('button', { name: '삭제' }) as HTMLButtonElement;
		expect(screen.getByRole('heading', { level: 2 }).classList.contains('text-sm')).toBe(true);
		expect(container.querySelector('.responsive-table-embedded')).not.toBeNull();
		expect(screen.getByText('ssh').classList.contains('pill-neutral')).toBe(true);
		expect(container.querySelector('[class*="bg-[#0B1220]"]')).toBeNull();
		await fireEvent.click(remove);
		await waitFor(() => expect(remove.disabled).toBe(true));
		expect(screen.getByText('ssh-key')).toBeTruthy();
		pending.resolve({});
		await waitFor(() => expect(keypairRead).toHaveBeenCalledTimes(2));
		expect(remove.disabled).toBe(true);
		expect(screen.getByText('ssh-key')).toBeTruthy();
		refresh.resolve([]);
		await waitFor(() => expect(screen.queryByText('ssh-key')).toBeNull());
		expect(screen.queryByRole('button', { name: '삭제' })).toBeNull();
	});

	it('blocks duplicate default-project updates and recovers after failure', async () => {
		api.get.mockImplementation((path: string) => Promise.resolve(path === '/api/v1/auth/projects'
			? [{ id: 'project', name: 'Project' }] : { default_project_id: '' }));
		const pending = deferred<unknown>();
		api.patch.mockReturnValue(pending.promise);
		render(ProjectsSection);
		const setDefault = await screen.findByRole('button', { name: '기본 설정' }) as HTMLButtonElement;
		await fireEvent.click(setDefault);
		expect(setDefault.disabled).toBe(true);
		await fireEvent.click(setDefault);
		expect(api.patch).toHaveBeenCalledTimes(1);
		pending.reject(new Error('failed'));
		await waitFor(() => expect(setDefault.disabled).toBe(false));
		expect(screen.getByRole('button', { name: '기본 설정' })).toBe(setDefault);
	});

	it('blocks duplicate project creation and re-enables submission after completion', async () => {
		const pending = deferred<{ id: string; name: string; description: string }>();
		api.get.mockResolvedValue({ domain_id: 'domain-1', can_create_project: true });
		api.post.mockReturnValue(pending.promise);
		render(CreateProjectModal, { onClose: vi.fn(), onSuccess: vi.fn() });
		await waitFor(() => expect((screen.getByLabelText(/프로젝트 이름/) as HTMLInputElement).disabled).toBe(false));
		await fireEvent.input(screen.getByLabelText(/프로젝트 이름/), { target: { value: 'New Project' } });
		const create = screen.getByRole('button', { name: '생성' }) as HTMLButtonElement;
		await fireEvent.click(create);
		expect(create.disabled).toBe(true);
		await fireEvent.click(create);
		expect(api.post).toHaveBeenCalledTimes(1);
		pending.resolve({ id: 'new', name: 'New Project', description: '' });
		await waitFor(() => expect(create.disabled).toBe(false));
	});

	it('keeps hidden native role names in read-only membership details without offering them for assignment', async () => {
		const member = { user_id: 'other', username: 'Other', email: '', source: 'direct', is_manager: false, is_owner: false, roles: ['admin'], direct_role_ids: ['native-uuid'], direct_roles: [{ id: 'native-uuid', name: 'admin', inherited_role_ids: [] }], effective_role_ids: ['native-uuid'], external_role_ids: [] };
		api.get.mockImplementation((path: string) => Promise.resolve(authorityFixture(path) ?? (path.endsWith('/assignable-roles') ? { is_owner: true, can_manage_owners: false, roles: [] } : { items: [member] })));
		render(ProjectSettingsSection);
		const row = (await screen.findByText('Other')).closest('tr')!;
		const details = row.querySelector('details')!;
		expect(details.querySelector('p')?.textContent).toContain('admin');
		expect(details.textContent).not.toContain('native-uuid');
		await fireEvent.click(screen.getByRole('button', { name: '역할 편집' }));
		expect(screen.queryByRole('checkbox', { name: /^admin\b/i })).toBeNull();
	});
	it('keeps member rows mounted during a direct-role update refresh', async () => {
		const member = { user_id: 'other', username: 'Other', email: '', source: 'direct', is_manager: false, is_owner: false, roles: ['project_member'], direct_role_ids: ['member'], direct_roles: [{ id: 'member', name: 'project_member', inherited_role_ids: [] }], effective_role_ids: ['member'], external_role_ids: [] };
		const refresh = deferred<{ items: typeof member[] }>();
		let loads = 0;
		api.get.mockImplementation((path: string) => authorityFixture(path) ? Promise.resolve(authorityFixture(path)) : path.endsWith('/assignable-roles') ? Promise.resolve({ is_owner: true, can_manage_owners: false, roles: [{ id: 'member', name: 'project_member', area: 'project', grade: 'member', implied_role_ids: [], inherited_role_ids: [] }, { id: 'admin', name: 'project_admin', area: 'project', grade: 'admin', implied_role_ids: ['member'], inherited_role_ids: ['member'] }] }) : ++loads === 1 ? Promise.resolve({ items: [member] }) : refresh.promise);
		api.put.mockResolvedValue({});
		render(ProjectSettingsSection);
		const originalRow = (await screen.findByText('Other')).closest('tr');
		await fireEvent.click(screen.getByRole('button', { name: '역할 편집' }));
		await fireEvent.click(screen.getByRole('checkbox', { name: /project_admin/ }));
		await fireEvent.click(screen.getByRole('button', { name: '역할 저장' }));
		await waitFor(() => expect(api.put).toHaveBeenCalledWith('/api/v1/projects/project/members/other/roles', { role_ids: ['member', 'admin'] }, 'token', 'project', { replayOnUnauthorized: false }));
		expect((screen.getByRole('button', { name: '역할 편집' }) as HTMLButtonElement).disabled).toBe(true);
		expect(screen.getByText('Other').closest('tr')).toBe(originalRow);
		refresh.resolve({ items: [{ ...member, is_manager: true }] });
		await waitFor(() => expect((screen.getByRole('button', { name: '역할 편집' }) as HTMLButtonElement).disabled).toBe(false));
		expect(screen.getByText('Other').closest('tr')).toBe(originalRow);
	});

	it('re-enables role saving after a rejected mutation and keeps selected grants', async () => {
		api.get.mockImplementation((path: string) => Promise.resolve(authorityFixture(path) ?? (path.endsWith('/assignable-roles') ? { is_owner: true, can_manage_owners: true, roles: [{ id: 'chat', name: 'research-chat_user', area: 'research', grade: 'user', implied_role_ids: [], inherited_role_ids: [] }] } : { items: [{ user_id: 'other', username: 'Other', source: 'direct', is_manager: false, roles: [], direct_role_ids: [], direct_roles: [], effective_role_ids: [], external_role_ids: [] }] })));
		const pending = deferred<unknown>(); api.put.mockReturnValue(pending.promise);
		render(ProjectSettingsSection);
		await fireEvent.click(await screen.findByRole('button', { name: '역할 편집' }));
		await fireEvent.click(screen.getByRole('checkbox', { name: /research-chat_user/ }));
		const save = screen.getByRole('button', { name: '역할 저장' }) as HTMLButtonElement;
		await fireEvent.click(save); expect(save.disabled).toBe(true);
		await fireEvent.click(save); expect(api.put).toHaveBeenCalledTimes(1);
		pending.reject(new Error('failed'));
		await waitFor(() => expect(save.disabled).toBe(false));
		expect((screen.getByRole('checkbox', { name: /research-chat_user/ }) as HTMLInputElement).checked).toBe(true);
	});


	it('removes old member actions before the next project replies', async () => {
		const member = { user_id: 'alpha-user', username: 'Alpha member', email: '', source: 'direct', is_manager: false, is_owner: false, roles: [], direct_role_ids: [], direct_roles: [], effective_role_ids: [], external_role_ids: [] };
		const members = deferred<{ items: typeof member[] }>();
		api.get.mockImplementation((path: string) => {
			const authority = authorityFixture(path); if (authority) return Promise.resolve(authority);
			if (path.endsWith('/assignable-roles')) return Promise.resolve({ is_owner: true, can_manage_owners: true, roles: [] });
			if (path.includes('/other/')) return members.promise;
			return Promise.resolve({ items: [member] });
		});
		render(ProjectSettingsSection);
		await screen.findByText('Alpha member');
		auth.update((state) => ({ ...state, projectId: 'other' }));
		await waitFor(() => expect(screen.queryByText('Alpha member')).toBeNull());
		expect(screen.queryByRole('button', { name: '역할 편집' })).toBeNull();
		members.resolve({ items: [{ ...member, user_id: 'beta-user', username: 'Beta member' }] });
		await screen.findByText('Beta member');
		expect(screen.queryByText('Alpha member')).toBeNull();
	});

	it('requires removal confirmation and never offers group-grant mutations', async () => {
		const direct = { user_id: 'direct', username: 'Direct user', email: '', source: 'direct', is_manager: false, is_owner: false, roles: ['project_member'], direct_role_ids: ['member'], direct_roles: [{ id: 'member', name: 'project_member', inherited_role_ids: [] }], effective_role_ids: ['member'], external_role_ids: [] };
		const group = { ...direct, user_id: 'group', username: 'Group user', source: 'group', direct_role_ids: [], direct_roles: [], external_role_ids: ['member'], group_name: 'Team' };
		api.get.mockImplementation((path: string) => Promise.resolve(authorityFixture(path) ?? (path.endsWith('/assignable-roles') ? { is_owner: true, can_manage_owners: true, roles: [{ id: 'member', name: 'project_member', area: 'project', grade: 'member', implied_role_ids: [], inherited_role_ids: [] }] } : { items: [direct, group] })));
		const decision = deferred<boolean>(); confirmDialog.mockReturnValueOnce(decision.promise);
		api.delete.mockResolvedValue({}); render(ProjectSettingsSection);
		await screen.findByText('Group user');
		expect(screen.getAllByRole('button', { name: '역할 편집' })).toHaveLength(1);
		expect(screen.getAllByRole('button', { name: '멤버 제거' })).toHaveLength(1);
		await fireEvent.click(screen.getByRole('button', { name: '멤버 제거' }));
		expect(api.delete).not.toHaveBeenCalled();
		decision.resolve(false);
		await waitFor(() => expect(confirmDialog).toHaveBeenCalledTimes(1));
		expect(api.delete).not.toHaveBeenCalled();
		await fireEvent.click(screen.getByRole('button', { name: '멤버 제거' }));
		await waitFor(() => expect(api.delete).toHaveBeenCalledWith('/api/v1/projects/project/members/direct', 'token', 'project', { replayOnUnauthorized: false }));
	});

	it('uses permissions API ownership and never offers administrator removal to a nonowner', async () => {
		permissionFixture.set({ permissions: { is_owner: false, is_manager: true, can_write: true, service_permissions: {} }, loading: false, error: '' });
		const member = { user_id: 'admin', username: 'Project admin', email: '', source: 'direct', is_manager: true, is_owner: false, roles: ['project_admin'], direct_role_ids: ['admin'], direct_roles: [{ id: 'admin', name: 'project_admin', inherited_role_ids: [] }], effective_role_ids: ['admin'], external_role_ids: [] };
		api.get.mockImplementation((path: string) => Promise.resolve(authorityFixture(path) ?? (path.endsWith('/assignable-roles') ? { is_owner: false, can_manage_owners: false, roles: [{ id: 'chat', name: 'research-chat_user', area: 'research', grade: 'user', implied_role_ids: [], inherited_role_ids: [] }] } : { items: [member] })));
		render(ProjectSettingsSection); await screen.findByText('Project admin');
		expect(screen.queryByRole('button', { name: '멤버 제거' })).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: '역할 편집' }));
		expect(screen.queryByRole('checkbox', { name: /^project_admin/ })).toBeNull();
		expect((screen.getByRole('checkbox', { name: /^research-chat_user/ }) as HTMLInputElement).disabled).toBe(false);
	});
	it('links verified domain managers to IAM invitations rather than calling retired project invitation APIs', async () => {
		(canManageDomain as Writable<boolean>).set(true);
		api.get.mockImplementation((path: string) => Promise.resolve(authorityFixture(path) ?? (path.endsWith('/assignable-roles') ? { roles: [], is_owner: false, can_manage_owners: false } : { items: [] })));
		render(ProjectSettingsSection);
		expect(screen.getByRole('link', { name: '이메일 초대' }).getAttribute('href')).toBe('/dashboard/iam/users');
		await waitFor(() => expect(api.get).toHaveBeenCalledTimes(5));
		expect(screen.queryByPlaceholderText('user@example.com')).toBeNull();
	});
	it('adds joined users with a foreign home identity through the existing role editor', async () => {
		api.get.mockImplementation((path: string) => Promise.resolve(authorityFixture(path) ?? (path.endsWith('/assignable-roles') ? { is_owner: true, can_manage_owners: true, roles: [{ id: 'reader-id', name: 'project_reader', area: 'project', grade: 'reader', implied_role_ids: [], inherited_role_ids: [] }] } : { items: [] })));
		api.put.mockResolvedValue({});
		render(ProjectSettingsSection);
		const picker = screen.getByRole('button', { name: '사용자' });
		await waitFor(() => expect((picker as HTMLButtonElement).disabled).toBe(false));
		await fireEvent.click(picker);
		await fireEvent.click(await screen.findByRole('option', { name: /Joined user.*joined@example.com/ }));
		await fireEvent.click(screen.getByRole('button', { name: '사용자 역할 할당' }));
		await fireEvent.click(screen.getByRole('checkbox', { name: /^project_reader/ }));
		await fireEvent.click(screen.getByRole('button', { name: '역할 저장' }));
		expect(api.put).toHaveBeenCalledWith('/api/v1/projects/project/members/joined-user/roles', { role_ids: ['reader-id'] }, 'token', 'project', { replayOnUnauthorized: false });
	});
});

it('shows a marked backup member without role/removal controls or an assignment candidate', async () => {
	const marker = { kind: 'auto_backup' as const };
	const member = { user_id: 'backup', username: 'Backup worker', email: '', source: 'direct', is_manager: false, is_owner: false, roles: ['member'], direct_role_ids: ['member'], direct_roles: [{ id: 'member', name: 'member', inherited_role_ids: [] }], effective_role_ids: ['member'], external_role_ids: [], system_account: marker };
	api.get.mockImplementation((path: string) => Promise.resolve(path.endsWith('/eligible-users')
		? [{ id: member.user_id, name: member.username, email: '', enabled: true, domain_id: 'accounts', system_account: marker }]
		: authorityFixture(path) ?? (path.endsWith('/assignable-roles') ? { is_owner: true, can_manage_owners: true, roles: [] } : { items: [member] })));
	render(ProjectSettingsSection);
	await screen.findByText('자동 백업용 시스템 계정');
	expect(screen.queryByRole('button', { name: '역할 편집' })).toBeNull();
	expect(screen.queryByRole('button', { name: '멤버 제거' })).toBeNull();
	expect(screen.queryByRole('option', { name: /Backup worker/ })).toBeNull();
	expect(api.put).not.toHaveBeenCalled();
	expect(api.delete).not.toHaveBeenCalled();
});
