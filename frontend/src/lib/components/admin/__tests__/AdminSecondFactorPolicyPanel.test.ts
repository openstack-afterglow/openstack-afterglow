import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get, writable } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'test-token', projectId: 'project-a', userId: 'user-a', sessionId: 'session-a', domainId: 'domain-a', identityDomainId: 'home-a', isSystemAdmin: true }),
	authReady: writable(true), projectSwitching: writable(false), logoutInProgress: writable(false),
}));
const mocks = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock('$lib/api/client', async () => ({
	api: { get: mocks.get, put: mocks.put },
	ApiError: (await import('$lib/api/errors')).ApiError,
}));

import { ApiError } from '$lib/api/client';
import { auth, logoutInProgress } from '$lib/stores/auth';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { t } from '$lib/i18n/ns/admin-system';
import { t as tc } from '$lib/i18n/ns/common';
import AdminSecondFactorPolicyPanel from '../AdminSecondFactorPolicyPanel.svelte';

const original = get(auth);
const path = '/api/v1/admin/second-factor-policy';
const initial = { scope: 'none', revision: 0, enabled: true };
const options = { cache: 'no-store', replayOnUnauthorized: false };
const scope = () => screen.findByRole<HTMLSelectElement>('combobox', { name: t('secondFactorPolicy.scope') });
const save = () => screen.getByRole<HTMLButtonElement>('button', { name: t('policies.save') });

beforeEach(() => {
	vi.resetAllMocks(); initLocale('en'); auth.set(original); logoutInProgress.set(false);
	mocks.get.mockResolvedValue(initial);
});
afterEach(() => { cleanup(); auth.set(original); logoutInProgress.set(false); initLocale('ko'); });

async function raise(to: 'admins' | 'all') {
	await fireEvent.change(await scope(), { target: { value: to } });
	await fireEvent.click(save());
	return within(await screen.findByRole('dialog', { name: t('secondFactorPolicy.confirmTitle') }));
}

describe('AdminSecondFactorPolicyPanel', () => {
	it('shows the three scopes and next-login behavior; only writes after confirmation', async () => {
		mocks.put.mockResolvedValue({ scope: 'all', revision: 1, enabled: true });
		render(AdminSecondFactorPolicyPanel);
		expect((await scope()).value).toBe('none');
		expect(save().disabled).toBe(true);
		expect(mocks.get).toHaveBeenCalledWith(path, original.token, original.projectId, { ...options, refresh: true });
		expect(screen.getByText(t('secondFactorPolicy.nextLogin'))).toBeTruthy();
		expect(within(await scope()).getAllByRole('option')).toHaveLength(3);
		const canceled = await raise('admins');
		expect(mocks.put).not.toHaveBeenCalled();
		await fireEvent.click(canceled.getByRole('button', { name: tc('actions.cancel') }));
		expect(mocks.put).not.toHaveBeenCalled();
		const dialog = await raise('all');
		await fireEvent.click(dialog.getByRole('button', { name: t('policies.save') }));
		await screen.findByText(t('secondFactorPolicy.saved'));
		expect(mocks.put).toHaveBeenCalledWith(path, { scope: 'all', revision: 0 }, original.token, original.projectId, options);
	});

	it('lowers the policy without confirmation and reloads on revision conflict', async () => {
		mocks.get.mockResolvedValueOnce({ scope: 'all', revision: 7, enabled: true })
			.mockResolvedValueOnce({ scope: 'admins', revision: 8, enabled: true });
		mocks.put.mockRejectedValue(new ApiError(409, 'second_factor_policy_revision_conflict'));
		render(AdminSecondFactorPolicyPanel);
		await fireEvent.change(await scope(), { target: { value: 'none' } });
		await fireEvent.click(save());
		expect(screen.queryByRole('dialog')).toBeNull();
		await screen.findByText(t('secondFactorPolicy.conflict'));
		expect(save().disabled).toBe(true);
		await fireEvent.click(screen.getByRole('button', { name: t('secondFactorPolicy.reload') }));
		await waitFor(async () => expect((await scope()).value).toBe('admins'));
		expect(mocks.put).toHaveBeenCalledTimes(1);
	});

	it('explains the lockout guard without discarding the draft', async () => {
		mocks.put.mockRejectedValue(new ApiError(409, 'second_factor_policy_enrolment_required'));
		render(AdminSecondFactorPolicyPanel);
		const dialog = await raise('admins');
		await fireEvent.click(dialog.getByRole('button', { name: t('policies.save') }));
		await screen.findByText(t('secondFactorPolicy.setupFirst'));
		expect((await scope()).value).toBe('admins');
		expect(save().disabled).toBe(false);
	});

	it('offers a reload after a read failure and makes a disabled policy read-only', async () => {
		mocks.get.mockRejectedValueOnce(new Error('failed')).mockResolvedValueOnce({ ...initial, enabled: false });
		render(AdminSecondFactorPolicyPanel);
		await screen.findByText(t('secondFactorPolicy.loadFailed'));
		await fireEvent.click(screen.getByRole('button', { name: t('secondFactorPolicy.reload') }));
		await screen.findByText(t('secondFactorPolicy.disabled'));
		expect((await scope()).disabled).toBe(true);
		expect(save().disabled).toBe(true);
		expect(mocks.put).not.toHaveBeenCalled();
	});

	it('drops the confirmation and does not carry its draft to a new session', async () => {
		render(AdminSecondFactorPolicyPanel);
		await raise('all');
		logoutInProgress.set(true);
		await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
		auth.set({ ...original, sessionId: 'session-b', token: 'test-token-b' });
		logoutInProgress.set(false);
		expect((await scope()).value).toBe('none');
		expect(mocks.put).not.toHaveBeenCalled();
	});

	it('ignores a previous owner’s in-flight write after switching sessions', async () => {
		let finish!: (policy: object) => void;
		mocks.put.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
		render(AdminSecondFactorPolicyPanel);
		const dialog = await raise('all');
		await fireEvent.click(dialog.getByRole('button', { name: t('policies.save') }));
		auth.set({ ...original, sessionId: 'session-b', token: 'test-token-b' });
		await waitFor(async () => expect((await scope()).value).toBe('none'));
		finish({ scope: 'all', revision: 1, enabled: true });
		await waitFor(async () => expect((await scope()).value).toBe('none'));
		expect(screen.queryByText(t('secondFactorPolicy.saved'))).toBeNull();
	});
});
