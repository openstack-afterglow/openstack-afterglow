import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { tick } from 'svelte';
import { readable, writable, get, type Writable } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { auth, authReady, clearAuth, logoutInProgress, projectSwitching, setLoginAuth } from '$lib/stores/auth';
import { pendingMcpConsentTicket, storeMcpConsentTicket } from '$lib/utils/mcpConsent';
import { storePendingInvitation, storePendingProviderLogin, takePendingInvitationPath, takePendingProviderLogin } from '$lib/utils/domainLogin';
import { siteConfig } from '$lib/config/site';
import { createAuthVerificationController } from '$lib/utils/authVerification';
import type { LoginOptions, LoginResponse } from '$lib/types/auth';
import type { SignupOptions } from '$lib/types/enrollmentPolicy';

const mocks = vi.hoisted(() => ({ get: vi.fn(), optionsGet: vi.fn(), signupGet: vi.fn(), post: vi.fn(), goto: vi.fn() }));

vi.mock('$app/env', () => ({ browser: true }));
vi.mock('$app/navigation', () => ({ goto: mocks.goto }));
vi.mock('$app/state', async () => (await import('../../../../__mocks__/sveltekit/store-page.svelte')).storePage(() => ({
	page: writable({ data: { mockup: { active: false } }, url: new URL('http://localhost/login') }),
})));
vi.mock('$lib/stores/theme', () => ({ resolvedTheme: readable('dark'), theme: writable('system') }));
vi.mock('$lib/api/client', async () => ({
	ApiError: (await import('$lib/api/errors')).ApiError,
	api: { get: mocks.get, post: mocks.post },
}));

import { ApiError } from '$lib/api/client';
import { page } from '$app/state';
import LoginPage from '../LoginPage.svelte';

const options: LoginOptions = { providers: [
	{ id: 'configured-oidc', name: 'Team SSO', kind: 'oidc', domain_id: 'team', domain_name: 'Team' },
	{ id: 'configured-saml', name: 'Lab SAML', kind: 'saml', domain_id: 'lab', domain_name: 'Lab' },
] };
const signupOptions: SignupOptions = { signup_enabled: true, signup_button_visible: true, smtp_configured: true, recovery_enabled: true };
const response: LoginResponse = {
	token: 'fresh', user_id: 'alice', username: 'Alice', project_id: 'home-project', project_name: 'Default', expires_at: null,
	identity_domain_id: 'home', identity_domain_name: 'Home', domain_id: 'home', domain_name: 'Home',
	available_domains: [{ id: 'home', name: 'Home' }, { id: 'team', name: 'Team' }],
};
const requestOptions = { cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false };
const loginPage = page as unknown as Writable<{ data: { mockup: { active: boolean } }; url: URL }>;

async function fillCredentials() {
	const username = screen.getByLabelText(/^Username or email/) as HTMLInputElement;
	const password = screen.getByLabelText(/^Password/) as HTMLInputElement;
	await fireEvent.input(username, { target: { value: 'alice@example.test' } });
	await fireEvent.input(password, { target: { value: 'secret' } });
	return { username, password, button: screen.getByRole('button', { name: /^sign in$/i }) as HTMLButtonElement };
}

async function openSso() {
	await fireEvent.click(screen.getByRole('button', { name: 'Sign in with SSO' }));
}

const changes = ['unmount', 'identity', 'identity ABA', 'token ABA', 'reauthenticate', 'reauthenticate ABA', 'logout ABA', 'scope ABA'] as const;
type Change = typeof changes[number];
function invalidate(change: Change, unmount: () => void) {
	const original = get(auth);
	const entry = get(loginPage);
	if (change === 'unmount') unmount();
	else if (change.startsWith('reauthenticate')) {
		loginPage.set({ ...entry, url: new URL('http://localhost/login?reauthenticate=1') });
		if (change.endsWith('ABA')) loginPage.set(entry);
	} else if (change === 'logout ABA' || change === 'scope ABA') {
		const flag = change === 'logout ABA' ? logoutInProgress : projectSwitching;
		flag.set(true); flag.set(false);
	} else {
		auth.set({ ...original, ...(change === 'token ABA' ? { token: 'rotated' }
			: { token: 'replacement', userId: 'bob', identityDomainId: 'other-home', domainId: 'other-home' }) });
		if (change.endsWith('ABA')) auth.set(original);
	}
}

beforeEach(() => {
	mocks.optionsGet.mockReset().mockResolvedValue(options);
	mocks.signupGet.mockReset().mockResolvedValue(signupOptions);
	mocks.get.mockReset().mockImplementation((path: string, ...args: unknown[]) => {
		if (path === '/api/v1/auth/login-options') return mocks.optionsGet(path, ...args);
		if (path === '/api/v1/auth/signup/options') return mocks.signupGet(path, ...args);
		if (path === '/api/v1/site-config') return Promise.resolve(get(siteConfig));
		throw new Error(`Unexpected GET in login fixture: ${path}`);
	});
	mocks.post.mockReset();
	mocks.goto.mockReset().mockResolvedValue(undefined);
	initLocale('en'); clearAuth(); sessionStorage.clear();
	logoutInProgress.set(false); projectSwitching.set(false);
	loginPage.set({ data: { mockup: { active: false } }, url: new URL('http://localhost/login') });
});
afterEach(() => { cleanup(); clearAuth(); logoutInProgress.set(false); projectSwitching.set(false); sessionStorage.clear(); initLocale('ko'); });

describe('public home-first login', () => {
	it('uses viewport-wide entry navigation and keeps the form in the scrollable auth panel', () => {
		const { container } = render(LoginPage);
		expect(container.querySelector('.auth-studio .entry-nav.full-width')).not.toBeNull();
		expect(container.querySelector('main.auth-layout .auth-panel form')).not.toBeNull();
	});

	it.each(['personal_project_retry_available', 'personal_project_recovery_required'] as const)(
		'requires fresh password for explicit personal setup recovery: %s', async (code) => {
		mocks.post.mockRejectedValueOnce(new ApiError(503, 'private-native-error', code));
		render(LoginPage);
		const inputs = await fillCredentials();
		await fireEvent.click(inputs.button);
		expect(inputs.password.value).toBe('');
		const retry = await screen.findByRole('button', { name: 'Retry personal workspace setup' }) as HTMLButtonElement;
		expect(retry.disabled).toBe(true);
		expect(mocks.post).toHaveBeenCalledOnce();
		expect(mocks.goto).not.toHaveBeenCalled();
		expect(document.body.textContent).not.toContain('private-native-error');
		mocks.post.mockResolvedValueOnce(response);
		await fireEvent.input(inputs.password, { target: { value: 'proof-again' } });
		await fireEvent.click(retry);
		await waitFor(() => expect(mocks.post).toHaveBeenNthCalledWith(2, '/api/v1/auth/personal-project/recovery',
			{ username: 'alice@example.test', password: 'proof-again' }, undefined, undefined, requestOptions));
		await waitFor(() => expect(get(auth).token).toBe('fresh'));
	});

	it('discards personal recovery mode on same-tick identity ABA', async () => {
		mocks.post.mockRejectedValueOnce(new ApiError(503, 'private-native-error', 'personal_project_retry_available'));
		const view = render(LoginPage);
		await fireEvent.click((await fillCredentials()).button);
		expect(await screen.findByRole('button', { name: 'Retry personal workspace setup' })).toBeTruthy();
		invalidate('identity ABA', view.unmount);
		await tick();
		expect(screen.queryByRole('button', { name: 'Retry personal workspace setup' })).toBeNull();
		expect((screen.getByLabelText(/^Username or email/) as HTMLInputElement).value).toBe('');
		expect((screen.getByLabelText(/^Password/) as HTMLInputElement).value).toBe('');
		expect(mocks.post).toHaveBeenCalledOnce();
	});

	it('shows credentials and recovery without waiting for either discovery; signup waits only for its own readiness', async () => {
		mocks.optionsGet.mockReturnValueOnce(Promise.withResolvers<LoginOptions>().promise);
		render(LoginPage);
		expect(screen.getByLabelText(/^Username or email/)).toBeTruthy();
		expect(screen.getByLabelText(/^Password/)).toBeTruthy();
		expect(screen.queryByLabelText(/^Domain/i)).toBeNull();
		expect((await screen.findByRole('link', { name: 'Sign up with email' })).getAttribute('href')).toBe('/signup');
		expect(screen.getByRole('link', { name: 'Recover account' }).getAttribute('href')).toBe('/recover');
		await waitFor(() => expect(mocks.optionsGet).toHaveBeenCalledWith('/api/v1/auth/login-options', undefined, undefined, requestOptions));
		expect(mocks.signupGet).toHaveBeenCalledExactlyOnceWith('/api/v1/auth/signup/options', undefined, undefined, requestOptions);
	});

	it.each([
		{ signup_button_visible: false }, { signup_enabled: false }, { smtp_configured: false },
		{ signup_button_visible: undefined }, { signup_button_visible: 'true' },
	])('hides only the signup link for unavailable or invalid public visibility %j', async overrides => {
		mocks.signupGet.mockResolvedValueOnce({ ...signupOptions, ...overrides });
		mocks.post.mockResolvedValueOnce({ authorize_url: 'javascript:invalid' });
		render(LoginPage); await waitFor(() => expect(mocks.signupGet).toHaveBeenCalledOnce()); await tick();
		expect(screen.queryByRole('link', { name: 'Sign up with email' })).toBeNull();
		expect(screen.getByRole('link', { name: 'Recover account' }).getAttribute('href')).toBe('/recover');
		expect((screen.getByRole('button', { name: /^sign in$/i }) as HTMLButtonElement).disabled).toBe(false);
		await openSso(); await fireEvent.click(await screen.findByRole('button', { name: 'Continue with Team SSO' }));
		expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/api/v1/auth/domains/team/providers/configured-oidc/authorize', {}, undefined, undefined, requestOptions);
	});

	it('fails closed only for the signup link when signup discovery fails', async () => {
		mocks.signupGet.mockRejectedValueOnce(new ApiError(503, 'private-signup-error'));
		mocks.post.mockResolvedValueOnce(response);
		render(LoginPage); await waitFor(() => expect(mocks.signupGet).toHaveBeenCalledOnce()); await tick();
		expect(screen.queryByRole('link', { name: 'Sign up with email' })).toBeNull();
		expect(screen.getByRole('link', { name: 'Recover account' })).toBeTruthy();
		expect(document.body.textContent).not.toContain('private-signup-error');
		await fireEvent.click((await fillCredentials()).button);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith('/dashboard'));
	});

	it.each(changes.filter(change => change !== 'unmount'))('retains page-lifetime signup discovery after %s', async change => {
		const pending = Promise.withResolvers<SignupOptions>(); mocks.signupGet.mockReturnValueOnce(pending.promise);
		const rendered = render(LoginPage);
		expect(screen.queryByRole('link', { name: 'Sign up with email' })).toBeNull();
		invalidate(change, rendered.unmount); pending.resolve(signupOptions);
		expect(await screen.findByRole('link', { name: 'Sign up with email' })).toBeTruthy();
		expect(mocks.signupGet).toHaveBeenCalledOnce(); expect(mocks.post).not.toHaveBeenCalled();
	});

	it.each([true, false])('discards signup discovery settled after unmount: success=%s', async success => {
		const pending = Promise.withResolvers<SignupOptions>(); mocks.signupGet.mockReturnValueOnce(pending.promise);
		const rendered = render(LoginPage); rendered.unmount();
		if (success) pending.resolve(signupOptions); else pending.reject(new Error('late failure'));
		await Promise.resolve(); await tick();
		expect(screen.queryByRole('link', { name: 'Sign up with email' })).toBeNull();
		expect(mocks.post).not.toHaveBeenCalled(); expect(mocks.goto).not.toHaveBeenCalled();
	});

	it.each([logoutInProgress, projectSwitching])('displays signup discovery during a session lock without enabling the link until release', async flag => {
		const pending = Promise.withResolvers<SignupOptions>(); mocks.signupGet.mockReturnValueOnce(pending.promise);
		render(LoginPage); flag.set(true); pending.resolve(signupOptions);
		const signup = (await screen.findByText('Sign up with email')).closest('a')!;
		expect(signup.getAttribute('aria-disabled')).toBe('true');
		expect(screen.getByText('Recover account').closest('a')!.getAttribute('aria-disabled')).toBe('true');
		flag.set(false); await tick();
		expect(signup.getAttribute('aria-disabled')).not.toBe('true');
		expect(mocks.signupGet).toHaveBeenCalledOnce(); expect(mocks.post).not.toHaveBeenCalled();
	});

	it('keeps provider choices off the main form until SSO is explicitly opened, without selecting a domain', async () => {
		render(LoginPage);
		await waitFor(() => expect(mocks.optionsGet).toHaveBeenCalledOnce());
		expect(screen.queryByRole('button', { name: 'Continue with Team SSO' })).toBeNull();
		await openSso();
		for (const provider of options.providers) expect(await screen.findByRole('button', { name: `Continue with ${provider.name}` })).toBeTruthy();
		expect(screen.queryByLabelText(/^Password/)).toBeNull();
		expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Organization SSO' }));
		expect(mocks.optionsGet).toHaveBeenCalledOnce();
		expect(mocks.post).not.toHaveBeenCalled();
		expect(screen.queryByLabelText(/^Domain/i)).toBeNull();
	});

	it('clears the password when changing methods, restores focus and preserves continuation intents without changing auth', async () => {
		storeMcpConsentTicket('m'.repeat(32)); storePendingInvitation('i'.repeat(32));
		render(LoginPage);
		await fillCredentials();
		await fireEvent.click(screen.getByRole('button', { name: 'Show password' }));
		expect((screen.getByLabelText(/^Password/) as HTMLInputElement).type).toBe('text');
		const original = get(auth);
		await openSso();
		await fireEvent.click(screen.getByRole('button', { name: 'Back to password sign-in' }));
		const username = screen.getByLabelText(/^Username or email/) as HTMLInputElement;
		expect(username.value).toBe('alice@example.test');
		expect((screen.getByLabelText(/^Password/) as HTMLInputElement).value).toBe('');
		expect((screen.getByLabelText(/^Password/) as HTMLInputElement).type).toBe('password');
		expect(document.activeElement).toBe(username);
		expect(get(auth)).toEqual(original);
		expect(pendingMcpConsentTicket()).toBe('m'.repeat(32));
		expect(takePendingInvitationPath()).toBe(`/invitations/${'i'.repeat(32)}`);
		expect(mocks.post).not.toHaveBeenCalled(); expect(mocks.goto).not.toHaveBeenCalled();
	});

	it('keeps discovery loading separate from credential locks and reuses the catalog across method changes', async () => {
		const pending = Promise.withResolvers<LoginOptions>(); mocks.optionsGet.mockReturnValueOnce(pending.promise);
		render(LoginPage);
		await openSso();
		expect(screen.getByText('Loading SSO sign-in options…')).toBeTruthy();
		expect(screen.queryByText('No SSO sign-in options are available right now.')).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: 'Back to password sign-in' }));
		await openSso();
		pending.resolve(options);
		expect(await screen.findByRole('button', { name: 'Continue with Team SSO' })).toBeTruthy();
		expect(mocks.optionsGet).toHaveBeenCalledOnce(); expect(mocks.post).not.toHaveBeenCalled();
	});

	it('shows an unavailable SSO choice list as empty only after successful discovery and allows return to credentials', async () => {
		mocks.optionsGet.mockResolvedValueOnce({ providers: [] });
		render(LoginPage);
		await openSso();
		expect(await screen.findByText('No SSO sign-in options are available right now.')).toBeTruthy();
		expect(screen.queryByText('Public sign-in providers cannot be discovered right now. Try again shortly.')).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: 'Back to password sign-in' }));
		expect(screen.getByLabelText(/^Password/)).toBeTruthy(); expect(mocks.post).not.toHaveBeenCalled();
	});

	it('disambiguates equal provider names by origin and authorizes only the chosen registration', async () => {
		mocks.optionsGet.mockResolvedValueOnce({ providers: options.providers.map(provider => ({ ...provider, name: 'GitLab' })) });
		mocks.post.mockRejectedValueOnce(new ApiError(503, 'private-authorize-error'));
		render(LoginPage); await openSso();
		expect(await screen.findByRole('button', { name: 'Continue with GitLab · Team' })).toBeTruthy();
		await fireEvent.click(screen.getByRole('button', { name: 'Continue with GitLab · Lab' }));
		expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/api/v1/auth/domains/lab/providers/configured-saml/authorize', {}, undefined, undefined, requestOptions);
		expect(await screen.findByText('This sign-in method is not available right now.')).toBeTruthy();
		expect(document.body.textContent).not.toContain('private-authorize-error');
		await fireEvent.click(screen.getByRole('button', { name: 'Back to password sign-in' }));
		expect(screen.queryByText('This sign-in method is not available right now.')).toBeNull();
	});

	it('keeps password login available when public provider discovery fails without exposing server text', async () => {
		mocks.optionsGet.mockRejectedValueOnce(new ApiError(503, 'private-provider-error'));
		mocks.post.mockResolvedValueOnce(response);
		render(LoginPage);
		await openSso();
		expect(await screen.findByText('Public sign-in providers cannot be discovered right now. Try again shortly.')).toBeTruthy();
		expect(document.body.textContent).not.toContain('private-provider-error');
		await fireEvent.click(screen.getByRole('button', { name: 'Back to password sign-in' }));
		const { password, button } = await fillCredentials();
		password.form!.requestSubmit(button);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith('/dashboard'));
	});

	it('submits filled credential controls even when autofill emitted no input event', async () => {
		const pending = Promise.withResolvers<LoginResponse>();
		mocks.post.mockReturnValueOnce(pending.promise);
		render(LoginPage);
		const username = screen.getByLabelText(/^Username or email/) as HTMLInputElement;
		const password = screen.getByLabelText(/^Password/) as HTMLInputElement;
		username.value = 'alice@example.test';
		password.value = 'autofilled-secret';
		password.form!.requestSubmit();
		password.form!.requestSubmit();
		await waitFor(() => expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/api/v1/auth/login',
			{ username: 'alice@example.test', password: 'autofilled-secret' }, undefined, undefined, requestOptions));
		pending.reject(new ApiError(401, 'invalid'));
		await screen.findByText('The username or email address, or password, is incorrect.');
		expect(mocks.goto).not.toHaveBeenCalled();
	});

	it('submits credentials natively once before disabled controls render, and disables all methods while pending', async () => {
		const pending = Promise.withResolvers<LoginResponse>();
		mocks.post.mockReturnValueOnce(pending.promise);
		render(LoginPage);
		const provider = screen.getByRole('button', { name: 'Sign in with SSO' }) as HTMLButtonElement;
		const { username, password, button } = await fillCredentials();
		const form = password.form!;
		form.requestSubmit(button); form.requestSubmit(button);
		await waitFor(() => expect(mocks.post).toHaveBeenCalledOnce());
		expect(mocks.post).toHaveBeenCalledWith('/api/v1/auth/login', { username: 'alice@example.test', password: 'secret' }, undefined, undefined, requestOptions);
		await waitFor(() => expect(button.disabled).toBe(true));
		expect(username.disabled).toBe(true); expect(password.disabled).toBe(true); expect(provider.disabled).toBe(true);
		await fireEvent.click(provider); expect(mocks.post).toHaveBeenCalledOnce();
		pending.reject(new ApiError(401, 'private-credential-error'));
		expect(await screen.findByText('The username or email address, or password, is incorrect.')).toBeTruthy();
		expect(button.disabled).toBe(false); expect(provider.disabled).toBe(false);
		expect(mocks.goto).not.toHaveBeenCalled(); expect(document.body.textContent).not.toContain('private-credential-error');
	});

	it('does not submit missing credentials through the native form', async () => {
		render(LoginPage);
		const password = screen.getByLabelText(/^Password/) as HTMLInputElement;
		await fireEvent.input(screen.getByLabelText(/^Username or email/), { target: { value: 'alice' } });
		password.form!.requestSubmit();
		expect(mocks.post).not.toHaveBeenCalled();
	});

	it('cancels composing and IME229 commit Enter in both credentials while ordinary Enter remains native', async () => {
		mocks.post.mockRejectedValueOnce(new ApiError(401, 'invalid'));
		render(LoginPage);
		const { username, password, button } = await fillCredentials();
		for (const input of [username, password]) {
			for (const options of [{ isComposing: true }, { keyCode: 229 }]) {
				const event = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true, ...options });
				await fireEvent(input, event); expect(event.defaultPrevented).toBe(true);
			}
			const enter = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true });
			await fireEvent(input, enter); expect(enter.defaultPrevented).toBe(false);
		}
		expect(mocks.post).not.toHaveBeenCalled();
		password.form!.requestSubmit(button);
		await waitFor(() => expect(mocks.post).toHaveBeenCalledOnce());
	});

	it('authorizes against the clicked provider origin once and locks provider selection and back navigation while pending', async () => {
		const pending = Promise.withResolvers<{ authorize_url: string }>();
		mocks.post.mockReturnValueOnce(pending.promise);
		render(LoginPage); await openSso();
		const provider = await screen.findByRole('button', { name: 'Continue with Lab SAML' }) as HTMLButtonElement;
		const back = screen.getByRole('button', { name: 'Back to password sign-in' }) as HTMLButtonElement;
		await fireEvent.click(provider); await fireEvent.click(provider); await fireEvent.click(back);
		expect(mocks.post).toHaveBeenCalledOnce();
		expect(mocks.post).toHaveBeenCalledWith('/api/v1/auth/domains/lab/providers/configured-saml/authorize', {}, undefined, undefined, requestOptions);
		expect(provider.disabled).toBe(true); expect(back.disabled).toBe(true);
		expect(screen.queryByLabelText(/^Password/)).toBeNull();
		pending.resolve({ authorize_url: 'javascript:alert(1)' });
		await waitFor(() => expect(provider.disabled).toBe(false));
		expect(back.disabled).toBe(false);
		expect(takePendingProviderLogin()).toBeNull(); expect(get(auth).token).toBeNull();
	});

	it.each(changes)('discards a late password session and clears credentials after %s, including synchronous ABA', async change => {
		const pending = Promise.withResolvers<LoginResponse>();
		mocks.post.mockImplementation((path: string) => path === '/api/v1/auth/login' ? pending.promise : Promise.resolve({}));
		const rendered = render(LoginPage);
		const { username, password, button } = await fillCredentials();
		password.form!.requestSubmit(button);
		expect(mocks.post).toHaveBeenCalledOnce();
		invalidate(change, rendered.unmount);
		await tick();
		if (change !== 'unmount') { expect(username.value).toBe(''); expect(password.value).toBe(''); }
		const currentToken = get(auth).token;
		pending.resolve(response);
		await waitFor(() => expect(mocks.post).toHaveBeenCalledWith('/api/v1/auth/logout', {}, response.token, undefined, requestOptions));
		expect(get(auth).token).toBe(currentToken); expect(mocks.goto).not.toHaveBeenCalled();
	});

	it.each(changes)('does not expose late password errors after %s', async change => {
		const pending = Promise.withResolvers<LoginResponse>(); mocks.post.mockReturnValueOnce(pending.promise);
		const rendered = render(LoginPage);
		const { password, button } = await fillCredentials(); password.form!.requestSubmit(button);
		invalidate(change, rendered.unmount);
		pending.reject(new ApiError(401, 'stale-error'));
		await tick(); await Promise.resolve(); await tick();
		expect(screen.queryByText('The username or email address, or password, is incorrect.')).toBeNull();
		expect(mocks.goto).not.toHaveBeenCalled(); expect(mocks.post).toHaveBeenCalledOnce();
	});

	it.each(changes.filter(change => change !== 'unmount'))('keeps slow public discovery usable after %s', async change => {
		const pending = Promise.withResolvers<LoginOptions>(); mocks.optionsGet.mockReturnValueOnce(pending.promise);
		const rendered = render(LoginPage);
		await waitFor(() => expect(mocks.optionsGet).toHaveBeenCalledOnce());
		invalidate(change, rendered.unmount); pending.resolve(options);
		await pending.promise; await tick();
		await openSso();
		expect(await screen.findByRole('button', { name: 'Continue with Team SSO' })).toBeTruthy();
		expect(mocks.optionsGet).toHaveBeenCalledOnce();
		expect(mocks.post).not.toHaveBeenCalled(); expect(mocks.goto).not.toHaveBeenCalled();
	});

	it.each([logoutInProgress, projectSwitching])('renders a slow public catalog during a session lock and enables it after release', async flag => {
		const pending = Promise.withResolvers<LoginOptions>(); mocks.optionsGet.mockReturnValueOnce(pending.promise);
		render(LoginPage);
		await waitFor(() => expect(mocks.optionsGet).toHaveBeenCalledOnce());
		await openSso();
		flag.set(true); pending.resolve(options);
		const provider = await screen.findByRole('button', { name: 'Continue with Team SSO' }) as HTMLButtonElement;
		expect(provider.disabled).toBe(true);
		flag.set(false); await tick();
		expect(provider.disabled).toBe(false);
		expect(mocks.optionsGet).toHaveBeenCalledOnce();
		expect(mocks.post).not.toHaveBeenCalled(); expect(mocks.goto).not.toHaveBeenCalled();
	});

	it.each(changes)('does not store a pending redirect from late provider authorization after %s', async change => {
		const pending = Promise.withResolvers<{ authorize_url: string }>(); mocks.post.mockReturnValueOnce(pending.promise);
		const rendered = render(LoginPage);
		await openSso();
		await fireEvent.click(await screen.findByRole('button', { name: 'Continue with Team SSO' }));
		invalidate(change, rendered.unmount);
		pending.resolve({ authorize_url: 'https://idp.example.test/authorize' });
		await pending.promise; await tick();
		expect(takePendingProviderLogin()).toBeNull(); expect(mocks.post).toHaveBeenCalledOnce(); expect(mocks.goto).not.toHaveBeenCalled();
	});

	it.each([['home-project', false], ['', false], ['home-project', true], ['', true]] as const)(
		'publishes personal readiness before continuing an invitation; projectless preserves all intents: project=%s multiple=%s', async (project, multiple) => {
			const verification = createAuthVerificationController(); verification.setEnabled(true);
			try {
				mocks.post.mockResolvedValueOnce({ ...response, project_id: project, default_project_id: 'hint-only', available_domains: multiple ? response.available_domains : [{ id: 'home', name: 'Home' }] });
				storeMcpConsentTicket('m'.repeat(32)); storePendingInvitation('i'.repeat(32));
				mocks.goto.mockImplementation(async () => { expect(get(authReady)).toBe(true); });
				render(LoginPage);
				const { password, button } = await fillCredentials(); password.form!.requestSubmit(button);
				const destination = project ? `/invitations/${'i'.repeat(32)}` : multiple ? '/select-domain' : '/select-project';
				await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith(destination));
				expect(get(authReady)).toBe(true);
				expect(get(auth)).toMatchObject({ projectId: project || null, projectName: project ? 'Default' : null, domainId: 'home', identityDomainId: 'home', federated: false });
				expect(mocks.get.mock.calls.some(([path]) => path === '/api/v1/auth/me')).toBe(false);
				expect(pendingMcpConsentTicket()).toBe('m'.repeat(32));
				expect(takePendingInvitationPath()).toBe(project ? null : `/invitations/${'i'.repeat(32)}`);
			} finally { verification.dispose(); }
		},
	);

	it('keeps the successful login pending during navigation so a second native submit cannot send again', async () => {
		const navigation = Promise.withResolvers<void>(); mocks.goto.mockReturnValueOnce(navigation.promise);
		mocks.post.mockResolvedValueOnce(response);
		render(LoginPage);
		const { password, button } = await fillCredentials(); password.form!.requestSubmit(button);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith('/dashboard'));
		expect(button.disabled).toBe(true); expect(password.value).toBe('');
		await fireEvent.input(password, { target: { value: 'another-secret' } });
		password.form!.requestSubmit(button);
		expect(mocks.post).toHaveBeenCalledOnce(); expect(mocks.goto).toHaveBeenCalledOnce();
		navigation.resolve();
	});

	it('allows public reauthenticate=1 while signed in without a domain and preserves the original session until fresh success', async () => {
		setLoginAuth({ token: 'original', userId: 'alice', identityDomainId: 'home', domainId: 'team', projectId: 'team-project' });
		loginPage.set({ data: { mockup: { active: false } }, url: new URL('http://localhost/login?reauthenticate=1') });
		mocks.post.mockResolvedValueOnce(response);
		render(LoginPage);
		expect(screen.getByRole('button', { name: 'Sign in with SSO' })).toBeTruthy();
		expect(get(auth)).toMatchObject({ token: 'original', domainId: 'team' }); expect(mocks.goto).not.toHaveBeenCalled();
		const { password, button } = await fillCredentials(); password.form!.requestSubmit(button);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith('/dashboard'));
		expect(get(auth)).toMatchObject({ token: 'fresh', identityDomainId: 'home', domainId: 'home' });
	});

	it.each([
		['project-a', false, false, '/dashboard'], ['', false, false, '/select-project'],
		['project-a', true, false, '/dashboard'], ['', true, false, '/select-domain'],
		['project-a', true, true, '/oauth/mcp/authorize'], ['', true, true, '/select-domain'],
	] as const)('keeps existing-session navigation normal for project=%s multiple=%s consent=%s', async (projectId, multiple, consent, target) => {
		setLoginAuth({ token: 'existing', userId: 'u', identityDomainId: 'home', domainId: 'team', projectId,
			availableDomains: multiple ? response.available_domains : [{ id: 'team', name: 'Team' }] });
		storePendingInvitation('i'.repeat(32)); if (consent) storeMcpConsentTicket('m'.repeat(32));
		render(LoginPage);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith(target));
		expect(mocks.optionsGet).not.toHaveBeenCalled(); expect(mocks.post).not.toHaveBeenCalled();
		expect(mocks.signupGet).not.toHaveBeenCalled();
		expect(takePendingInvitationPath()).toBe(`/invitations/${'i'.repeat(32)}`);
		if (consent) expect(pendingMcpConsentTicket()).toBe('m'.repeat(32));
	});

	it('rejects and revokes a fresh password response with missing identity metadata', async () => {
		mocks.post.mockImplementation(async (path: string) => path === '/api/v1/auth/login' ? { ...response, identity_domain_id: '' } : {});
		render(LoginPage);
		const { password, button } = await fillCredentials(); password.form!.requestSubmit(button);
		await waitFor(() => expect(mocks.post).toHaveBeenCalledWith('/api/v1/auth/logout', {}, response.token, undefined, requestOptions));
		expect(get(auth).token).toBeNull(); expect(mocks.goto).not.toHaveBeenCalled();
	});

	it('starts in a personal project without listing the account identity as a workspace', async () => {
		const domains = [{ id: 'personal', name: 'Personal', kind: 'personal' as const }, { id: 'team', name: 'Team', kind: 'organization' as const }];
		mocks.post.mockResolvedValueOnce({ ...response, identity_domain_id: 'account', identity_domain_name: 'account', domain_id: 'personal', domain_name: 'Personal',
			project_id: 'personal-primary', project_name: 'alice-c8f572', available_domains: domains });
		render(LoginPage);
		const { password, button } = await fillCredentials(); password.form!.requestSubmit(button);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith('/dashboard'));
		expect(get(auth)).toMatchObject({ identityDomainId: 'account', domainId: 'personal', projectId: 'personal-primary', availableDomains: domains });
	});

	it.each([{ domainId: '', providerId: 'provider' }, { domainId: 'team', providerId: '' }])('consumes but rejects malformed pending provider origin $domainId/$providerId', pending => {
		storePendingProviderLogin(pending);
		expect(takePendingProviderLogin()).toBeNull();
		expect(sessionStorage.getItem('afterglow_provider_login')).toBeNull();
	});
});

describe('portable registered-source login entry', () => {
	it('returns a fresh password login to the exact canonical source page', async () => {
		const path = '/lumen/sources/runs/run-1/citation-1';
		loginPage.set({ data: { mockup: { active: false } }, url: new URL(`http://localhost/login?lumen_source=${encodeURIComponent(path)}`) });
		mocks.post.mockResolvedValueOnce(response);
		render(LoginPage);
		const { password, button } = await fillCredentials();
		password.form!.requestSubmit(button);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith(path));
		expect(sessionStorage.getItem('afterglow_lumen_source_continuation')).toBeNull();
	});
	it('ignores external source parameters and keeps the existing login destination', async () => {
		loginPage.set({ data: { mockup: { active: false } }, url: new URL('http://localhost/login?lumen_source=https%3A%2F%2Fevil.example') });
		mocks.post.mockResolvedValueOnce(response);
		render(LoginPage);
		const { password, button } = await fillCredentials();
		password.form!.requestSubmit(button);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith('/dashboard'));
	});
});

describe('password second factor', () => {
	it('keeps the original request and screen when no factor challenge is returned', async () => {
		mocks.post.mockResolvedValueOnce(response);
		render(LoginPage);
		await fireEvent.click((await fillCredentials()).button);
		await waitFor(() => expect(get(auth).token).toBe(response.token));
		expect(mocks.post).toHaveBeenCalledOnce();
		expect(mocks.post.mock.calls[0][1]).not.toHaveProperty('code');
		expect(screen.queryByLabelText(/^Authenticator code/)).toBeNull();
	});
	it('resends the original login with a code, surviving rejection of a stored session', async () => {
		const attempt = Promise.withResolvers<LoginResponse>();
		mocks.post.mockReturnValueOnce(attempt.promise).mockResolvedValueOnce(response);
		setLoginAuth({ token: 'previous-session', userId: 'alice', domainId: 'home', projectId: 'home-project' });
		loginPage.set({ ...get(loginPage), url: new URL('http://localhost/login?reauthenticate=1') });
		render(LoginPage);
		await fireEvent.click((await fillCredentials()).button);
		clearAuth({ broadcast: false });
		attempt.reject(new ApiError(401, '', 'second_factor_required'));
		const input = await screen.findByLabelText(/^Authenticator code/);
		await fireEvent.input(input, { target: { value: '012345' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Verify code' }));
		await waitFor(() => expect(mocks.post).toHaveBeenCalledTimes(2));
		expect(mocks.post.mock.calls[1].slice(0, 2)).toEqual(['/api/v1/auth/login', { ...mocks.post.mock.calls[0][1], code: '012345' }]);
		await waitFor(() => expect(get(auth).token).toBe(response.token));
		expect(screen.queryByLabelText(/^Authenticator code/)).toBeNull();
	});

	it('forgets the login secret on cancellation', async () => {
		mocks.post.mockRejectedValueOnce(new ApiError(401, '', 'second_factor_required'));
		render(LoginPage);
		await fireEvent.click((await fillCredentials()).button);
		await fireEvent.click(await screen.findByRole('button', { name: 'Cancel' }));
		expect(screen.getByLabelText<HTMLInputElement>(/^Password/).value).toBe('');
	});

	it('requires administrator setup and shows recovery codes before returning to login', async () => {
		mocks.post.mockRejectedValueOnce(new ApiError(403, '', 'second_factor_enrolment_required', undefined, undefined, undefined, undefined, { enrolmentTicket: 'demo-enrolment' }))
			.mockResolvedValueOnce({ secret: 'DEMOSETUPKEY', otpauth_uri: 'otpauth://totp/Afterglow:fixture?secret=DEMOSETUPKEY', expires_in: 900 })
			.mockResolvedValueOnce({ recovery_codes: ['demo-recovery'], login_required: true });
		render(LoginPage);
		await fireEvent.click((await fillCredentials()).button);
		await fireEvent.click(await screen.findByRole('button', { name: 'Start setup' }));
		expect(await screen.findByRole('img', { name: 'Authenticator setup QR code' })).toBeTruthy();
		expect(screen.getByText('DEMOSETUPKEY')).toBeTruthy();
		await fireEvent.input(screen.getByLabelText(/^Authenticator code/), { target: { value: '123456' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Verify code' }));
		expect(await screen.findByText('demo-recovery')).toBeTruthy();
		expect(screen.queryByText('DEMOSETUPKEY')).toBeNull();
		expect(mocks.goto).not.toHaveBeenCalled();
		expect(mocks.post.mock.calls.slice(1).map(call => call.slice(0, 2))).toEqual([
			['/api/v1/auth/providers/second-factor/enrolment', { ticket: 'demo-enrolment' }],
			['/api/v1/auth/providers/second-factor/enrolment/confirm', { ticket: 'demo-enrolment', code: '123456' }],
		]);
		await fireEvent.click(screen.getByRole('button', { name: 'I saved my recovery codes' }));
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith('/login?reauthenticate=1', { replaceState: true }));
		expect(screen.queryByText('demo-recovery')).toBeNull();
	});
});
