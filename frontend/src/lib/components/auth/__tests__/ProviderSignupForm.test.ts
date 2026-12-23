import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { LOCALES } from '$lib/i18n/locales';
import { t } from '$lib/i18n/ns/domain-auth';
import ProviderSignupForm from '../ProviderSignupForm.svelte';

const mocks = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: { post: mocks.post }, ApiError }));

const base = '/api/v1/auth/providers/signup';
const ticket = { signup_ticket: 'private-signup-ticket', domain_id: 'team', email: 'alice@example.com', username: 'alice', provider_name: 'GitLab', expires_in: 900 };
const chosen = ['correct', 'horse', 'battery', 'staple'].join('-');
const labelled = (id: string, key: Parameters<typeof t>[0]) => {
	const input = document.getElementById(id) as HTMLInputElement;
	expect(document.querySelector(`label[for="${id}"]`)?.textContent).toContain(t(key));
	return input;
};
const secretField = () => labelled('provider-signup-secret', 'onboarding.password');
const confirmField = () => labelled('provider-signup-confirm', 'onboarding.passwordConfirm');
const codeField = () => screen.getByRole('textbox', { name: new RegExp(t('providerSignup.code')) }) as HTMLInputElement;
const click = (key: Parameters<typeof t>[0]) => fireEvent.click(screen.getByRole('button', { name: t(key) }));
const view = () => render(ProviderSignupForm, { ticket, loginPath: '/login?reauthenticate=1' });

async function toCode() {
	mocks.post.mockResolvedValueOnce({ sent: true, verified: false, expires_in: 600, resends_remaining: 2 });
	await click('providerSignup.sendCode');
	return await screen.findByRole('button', { name: t('providerSignup.verifyCode') });
}
async function toSecret() {
	await toCode();
	mocks.post.mockResolvedValueOnce({ verified: true });
	await fireEvent.input(codeField(), { target: { value: '123456' } });
	await click('providerSignup.verifyCode');
	await screen.findByRole('button', { name: t('providerSignup.submit') });
}

beforeEach(() => { vi.resetAllMocks(); initLocale('en'); });
afterEach(() => { cleanup(); initLocale('ko'); });

describe('ProviderSignupForm', () => {
	it('shows the provider identity as fixed text and offers no way to edit the email', () => {
		view();
		expect(screen.getByText('alice@example.com').tagName).toBe('DD');
		expect(screen.getByText('GitLab')).toBeTruthy();
		expect(screen.getByText(t('providerSignup.emailFixed'))).toBeTruthy();
		expect(screen.queryByRole('textbox')).toBeNull();
		expect(document.querySelector('input[type="email"]')).toBeNull();
		expect(document.body.textContent).not.toContain('private-signup-ticket');
	});

	it('requires the mailed code before the secret fields exist, then submits only the ticket and the secret', async () => {
		view();
		await toCode();
		expect(mocks.post.mock.calls[0].slice(0, 2)).toEqual([`${base}/code`, { signup_ticket: ticket.signup_ticket }]);
		const code = codeField();
		expect(code.getAttribute('autocomplete')).toBe('one-time-code'); expect(code.getAttribute('inputmode')).toBe('numeric');
		expect(document.activeElement).toBe(code);
		expect(document.querySelector('input[type="password"]')).toBeNull();
		await fireEvent.input(code, { target: { value: '12a' } }); await click('providerSignup.verifyCode');
		expect(mocks.post).toHaveBeenCalledOnce(); expect(code.getAttribute('aria-invalid')).toBe('true');
		mocks.post.mockResolvedValueOnce({ verified: true });
		await fireEvent.input(code, { target: { value: ' 123456 ' } }); await click('providerSignup.verifyCode');
		await screen.findByRole('button', { name: t('providerSignup.submit') });
		expect(mocks.post.mock.calls[1].slice(0, 2)).toEqual([`${base}/verify`, { signup_ticket: ticket.signup_ticket, code: '123456' }]);
		expect(document.activeElement).toBe(secretField());
		expect(secretField().getAttribute('autocomplete')).toBe('new-password');
		mocks.post.mockResolvedValueOnce({ status: 'pending', email: ticket.email, username: ticket.username });
		await fireEvent.input(secretField(), { target: { value: chosen } });
		await fireEvent.input(confirmField(), { target: { value: chosen } });
		await click('providerSignup.submit');
		await screen.findByText(t('providerSignup.submitted', { email: ticket.email }));
		expect(mocks.post.mock.calls[2].slice(0, 2)).toEqual([base, { signup_ticket: ticket.signup_ticket, password: chosen, password_confirm: chosen }]);
		expect(Object.keys(mocks.post.mock.calls[2][1])).not.toContain('email');
		// Never signed in: the only way forward is back to the login page.
		expect(screen.getByRole('link', { name: t('common.backToLogin') }).getAttribute('href')).toBe('/login?reauthenticate=1');
		expect(document.querySelector('input[type="password"]')).toBeNull();
	});

	it.each([['elevenchars', 'elevenchars', 'onboarding.passwordTooShort'], [chosen, `${chosen}x`, 'onboarding.passwordMismatch'], ['', '', 'onboarding.required']] as const)(
		'refuses %s / %s locally with a field error', async (secret, confirmation, key) => {
			view(); await toSecret();
			await fireEvent.input(secretField(), { target: { value: secret } });
			await fireEvent.input(confirmField(), { target: { value: confirmation } });
			await click('providerSignup.submit');
			expect(mocks.post).toHaveBeenCalledTimes(2);
			expect(screen.getAllByRole('alert').some(node => node.textContent === t(key))).toBe(true);
		});

	it.each([
		['signup_code_invalid', 'providerSignup.error.codeInvalid', false],
		['signup_code_expired', 'providerSignup.error.codeExpired', false],
		['signup_code_attempts_exceeded', 'providerSignup.error.attempts', true],
		['invalid_signup_ticket', 'providerSignup.error.expired', true],
		['signup_email_not_allowed', 'providerSignup.error.notAllowed', true],
	] as const)('maps %s to a clear message and closes the form only when it is terminal', async (code, key, terminal) => {
		view(); await toCode();
		mocks.post.mockRejectedValueOnce(new ApiError(code.includes('attempts') ? 429 : 403, 'private-server-text', code));
		await fireEvent.input(codeField(), { target: { value: '654321' } }); await click('providerSignup.verifyCode');
		await screen.findByText(t(key));
		expect(document.body.textContent).not.toContain('private-server-text');
		expect(!!screen.queryByRole('button', { name: t('providerSignup.verifyCode') })).toBe(!terminal);
		if (!terminal) expect(codeField().value).toBe('');
	});

	it.each([
		['signup_code_cooldown', 429, 'providerSignup.error.cooldown'],
		['signup_code_delivery_failed', 503, 'providerSignup.error.delivery'],
		['signup_code_resend_limit', 429, 'providerSignup.error.resendLimit'],
	] as const)('reports %s when a code cannot be sent', async (code, status, key) => {
		view();
		mocks.post.mockRejectedValueOnce(new ApiError(status, '', code)); await click('providerSignup.sendCode');
		await screen.findByText(t(key));
	});

	it.each([
		['signup_approval_pending', 'providerSignup.submittedTitle'],
		['signup_approval_rejected', 'signup.approval.rejectedTitle'],
	] as const)('shows the decision for %s instead of an error', async (code, key) => {
		view(); await toSecret();
		mocks.post.mockRejectedValueOnce(new ApiError(403, code, code));
		await fireEvent.input(secretField(), { target: { value: chosen } });
		await fireEvent.input(confirmField(), { target: { value: chosen } });
		await click('providerSignup.submit');
		await screen.findByText(t(key));
		expect(document.querySelector('input[type="password"]')).toBeNull();
	});

	it('keeps the form after an unknown outcome so the same request can be submitted again', async () => {
		view(); await toSecret();
		mocks.post.mockRejectedValueOnce(new ApiError(503, '', 'signup_account_outcome_unknown'));
		await fireEvent.input(secretField(), { target: { value: chosen } });
		await fireEvent.input(confirmField(), { target: { value: chosen } });
		await click('providerSignup.submit');
		await screen.findByText(t('providerSignup.error.unknownOutcome'));
		await waitFor(() => expect(secretField().value).toBe(''));
		expect(screen.getByRole('button', { name: t('providerSignup.submit') })).toBeTruthy();
	});

	it('skips the code step when the mailbox is already confirmed for this ticket', async () => {
		view();
		mocks.post.mockResolvedValueOnce({ sent: false, verified: true, expires_in: 0, resends_remaining: 0 });
		await click('providerSignup.sendCode');
		await screen.findByRole('button', { name: t('providerSignup.submit') });
	});

	it.each(LOCALES)('renders every label from the %s catalog', async locale => {
		initLocale(locale); view();
		expect(screen.getByRole('button', { name: t('providerSignup.sendCode') })).toBeTruthy();
		expect(screen.getByText(t('providerSignup.description', { provider: 'GitLab' }))).toBeTruthy();
		await toSecret();
		expect(secretField()).toBeTruthy(); expect(confirmField()).toBeTruthy();
		expect(screen.getByText(t('providerSignup.verified'))).toBeTruthy();
	});
});
