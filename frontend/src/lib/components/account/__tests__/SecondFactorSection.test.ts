import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { get } from 'svelte/store';
import { auth, authReady, setLoginAuth, clearAuth } from '$lib/stores/auth';
import { secondFactorResultPending } from '$lib/stores/secondFactorResult';
import { ApiError } from '$lib/api/errors';
import { initLocale } from '$lib/i18n/runtime.svelte';
import SecondFactorSection from '../SecondFactorSection.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), goto: vi.fn() }));
vi.mock('$app/environment', () => ({ browser: true }));
vi.mock('$app/navigation', () => ({ goto: mocks.goto }));
vi.mock('$lib/api/client', async importOriginal => ({ ...await importOriginal<typeof import('$lib/api/client')>(), api: { get: mocks.get, post: mocks.post } }));
const base = '/api/v1/profile/second-factor';
const status = { state: 'none', required: false, ready: true, enforced: false, operator_rules: false, stray_credentials: 0, recovery_codes_remaining: 0 };
const active = { ...status, state: 'active', enforced: true, recovery_codes_remaining: 10 };
beforeEach(() => {
	vi.resetAllMocks(); initLocale('en');
	setLoginAuth({ token: 'profile-demo', userId: 'alice', projectId: 'project', domainId: 'home' });
	authReady.set(true);
	mocks.get.mockResolvedValue(status);
	mocks.goto.mockResolvedValue(undefined);
});
afterEach(() => { cleanup(); clearAuth(); initLocale('ko'); });

const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }));
async function verify(name: string, code = '123456', recovery = false) {
	if (recovery) await click('Use a recovery code');
	await fireEvent.input(screen.getByLabelText(recovery ? /^Recovery code/ : /^Authenticator code/), { target: { value: code } });
	await click(name);
}

describe('account second factor', () => {
	it('enables, lets the user copy the one-time result, then clears the session on acknowledgement', async () => {
		const confirm = Promise.withResolvers<{recovery_codes: string[]}>();
		mocks.post.mockResolvedValueOnce({ secret: 'DEMOSETUP', otpauth_uri: 'otpauth://totp/Demo?secret=DEMOSETUP', expires_in: 900 }).mockReturnValueOnce(confirm.promise);
		const copy = vi.fn().mockResolvedValue(undefined);
		const spy = vi.spyOn(window, 'navigator', 'get').mockReturnValue({ clipboard: { writeText: copy } } as unknown as Navigator);
		try {
			render(SecondFactorSection);
			await click('Start setup');
			await screen.findByRole('img', { name: /setup QR/ });
			await verify('Verify code');
			expect(get(secondFactorResultPending)).toBe(true);
			confirm.resolve({ recovery_codes: ['demo-profile-recovery'] });
			expect(await screen.findByText('demo-profile-recovery')).toBeTruthy();
			expect(get(secondFactorResultPending)).toBe(true);
			expect(mocks.goto).not.toHaveBeenCalled();
			await click('Copy recovery codes');
			expect(copy).toHaveBeenCalledWith('demo-profile-recovery\n');
			expect(await screen.findByText('Recovery codes copied.')).toBeTruthy();
			expect(mocks.post.mock.calls.map(call => call.slice(0, 3))).toEqual([
				[`${base}/enrolment`, {}, 'profile-demo'], [`${base}/enrolment/confirm`, { code: '123456' }, 'profile-demo'],
			]);
			await click('I saved my recovery codes');
			await waitFor(() => expect(get(secondFactorResultPending)).toBe(false));
			expect(get(auth).token).toBeNull();
			expect(mocks.goto).toHaveBeenCalledWith('/login?reauthenticate=1', { replaceState: true });
			expect(screen.queryByText('demo-profile-recovery')).toBeNull();
		} finally { spy.mockRestore(); }
	});
	it('uses a recovery code to disable and shows the result before navigation', async () => {
		mocks.get.mockResolvedValue(active);
		mocks.post.mockResolvedValue({ state: 'none' });
		render(SecondFactorSection);
		await click('Disable two-factor authentication');
		await verify('Disable two-factor authentication', 'demo-code', true);
		expect(await screen.findByText(/all sessions were ended/)).toBeTruthy();
		expect(mocks.post.mock.calls[0].slice(0, 2)).toEqual([`${base}/disable`, { code: 'demo-code' }]);
		expect(mocks.goto).not.toHaveBeenCalled();
		await click('Back to sign-in');
		expect(mocks.goto).toHaveBeenCalledOnce();
	});
	it('replaces recovery codes without signing out and refreshes the status', async () => {
		mocks.get.mockResolvedValue(active);
		mocks.post.mockResolvedValue({ recovery_codes: ['replacement-demo'] });
		render(SecondFactorSection);
		await click('Replace recovery codes');
		await verify('Replace recovery codes');
		await screen.findByText('replacement-demo');
		await click('I saved my recovery codes');
		await waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(2));
		expect(mocks.post.mock.calls[0].slice(0, 2)).toEqual([`${base}/recovery-codes`, { code: '123456' }]);
		expect(mocks.goto).not.toHaveBeenCalled();
		expect(get(auth).token).toBe('profile-demo');
	});
	it('hides the entire section when the feature is off', async () => {
		mocks.get.mockRejectedValue(new ApiError(403, '', 'second_factor_disabled'));
		render(SecondFactorSection);
		await waitFor(() => expect(mocks.get).toHaveBeenCalledOnce());
		expect(screen.queryByRole('heading', { name: 'Two-factor authentication' })).toBeNull();
		expect(screen.queryByRole('alert')).toBeNull();
	});
});
