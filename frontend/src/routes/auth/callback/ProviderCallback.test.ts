import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { tick } from 'svelte';
import { get, writable, type Writable } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { auth, authReady, clearAuth, logoutInProgress, projectSwitching, setLoginAuth } from '$lib/stores/auth';
import { ApiError } from '$lib/api/errors';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { t } from '$lib/i18n/ns/domain-auth';
import { storePendingInvitation, storePendingProviderLogin, takePendingInvitationPath } from '$lib/utils/domainLogin';
import { pendingMcpConsentTicket, storeMcpConsentTicket } from '$lib/utils/mcpConsent';
import { createAuthVerificationController } from '$lib/utils/authVerification';
import Page from './+page.svelte';
import type * as ExperienceModule from '$lib/utils/experience';

const mocks = vi.hoisted(() => ({
	get: vi.fn(), post: vi.fn(), goto: vi.fn(), experienceBegin: vi.fn(), experienceApplied: vi.fn(),
	experienceDiscarded: vi.fn(), experienceMessage: vi.fn(), experienceState: vi.fn(),
}));
vi.mock('$app/navigation', () => ({ goto: mocks.goto }));
vi.mock('$app/state', async () => (await import('../../../__mocks__/sveltekit/store-page.svelte')).storePage(() => ({ page: writable({ url: new URL('http://localhost/auth/callback?code=code&state=state'), data: {} }) })));
vi.mock('$lib/api/client', () => ({ api: { get: mocks.get, post: mocks.post }, ApiError }));
vi.mock('$lib/utils/experience', async importOriginal => {
	const actual = await importOriginal<typeof ExperienceModule>();
	return {
		...actual,
		beginExperienceAction: mocks.experienceBegin,
		beginExperienceLoad: mocks.experienceBegin,
		experienceApplied: mocks.experienceApplied,
		experienceDiscarded: mocks.experienceDiscarded,
		experienceMessage: mocks.experienceMessage,
		experienceState: mocks.experienceState,
	};
});
import { page } from '$app/state';
const callbackPage = page as unknown as Writable<{ url: URL; data: object }>;
const response = {
	token: 'provider-token', user_id: 'alice', username: 'alice',
	project_id: 'default-home', project_name: 'Default', expires_at: null,
	identity_domain_id: 'home', identity_domain_name: 'Home', domain_id: 'home', domain_name: 'Home',
	available_domains: [{ id: 'home', name: 'Home' }, { id: 'team', name: 'Team' }], can_create_domain: true,
};
const linkResponse = { linked: true, domain_id: 'team', domain_name: 'Team', provider_id: 'provider' };
beforeEach(() => {
	vi.resetAllMocks();
	sessionStorage.clear();
	clearAuth();
	callbackPage.set({ url: new URL('http://localhost/auth/callback?code=code&state=state'), data: {} });
	logoutInProgress.set(false); projectSwitching.set(false);
	initLocale('en');
	storePendingProviderLogin({ domainId: 'team', providerId: 'provider' });
	mocks.post.mockResolvedValue(response);
	mocks.goto.mockResolvedValue(undefined);
	mocks.experienceApplied.mockResolvedValue(undefined);
});
afterEach(() => { cleanup(); clearAuth(); sessionStorage.clear(); initLocale('ko'); });

describe('provider home-first handoff', () => {
	it('resumes invitation before MCP after publishing an established provider session', async () => {
		storePendingInvitation('i'.repeat(32));
		storeMcpConsentTicket('m'.repeat(32));
		render(Page);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith(`/invitations/${'i'.repeat(32)}`, { replaceState: true }));
		expect(get(auth)).toMatchObject({ token: 'provider-token', identityDomainId: 'home', domainId: 'home', projectId: response.project_id, federated: true, availableDomains: response.available_domains });
		expect(takePendingInvitationPath()).toBeNull();
		expect(pendingMcpConsentTicket()).toBe('m'.repeat(32));
	});

	it.each([
		['project-a', false], ['', false], ['project-a', true], ['', true],
	] as const)('publishes provider readiness before choosing a domain for home project=%s multiple=%s', async (project, multiple) => {
		const verification = createAuthVerificationController();
		verification.setEnabled(true);
		try {
			mocks.post.mockResolvedValueOnce({ ...response, project_id: project, default_project_id: 'hint-only',
				available_domains: multiple ? response.available_domains : [{ id: 'home', name: 'Home' }] });
			storePendingInvitation('i'.repeat(32)); storeMcpConsentTicket('m'.repeat(32));
			mocks.goto.mockImplementation(async () => { expect(get(authReady)).toBe(true); });
			render(Page);
			await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith(project ? `/invitations/${'i'.repeat(32)}` : multiple ? '/select-domain' : '/select-project', { replaceState: true }));
			expect(get(authReady)).toBe(true);
			expect(get(auth)).toMatchObject({ projectId: project || null, projectName: project ? response.project_name : null, domainId: 'home', identityDomainId: 'home', federated: true });
			expect(takePendingInvitationPath()).toBe(project ? null : `/invitations/${'i'.repeat(32)}`);
			expect(pendingMcpConsentTicket()).toBe('m'.repeat(32));
			expect(mocks.get).not.toHaveBeenCalled();
		} finally { verification.dispose(); }
	});

	it('accepts a home-consistent fresh response when tab-local pending storage is unavailable', async () => {
		sessionStorage.removeItem('afterglow_provider_login');
		render(Page);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith('/dashboard', { replaceState: true }));
		expect(get(auth)).toMatchObject({ token: response.token, domainId: 'home', identityDomainId: 'home' });
	});

	it('confirms original-account attachment without logging in or consuming continuation intents', async () => {
		storePendingInvitation('i'.repeat(32));
		storeMcpConsentTicket('m'.repeat(32));
		mocks.post.mockRejectedValueOnce(new ApiError(409, 'account_link_required', 'account_link_required', { link_token: 'secret-link-ticket', domain_id: 'team' }));
		const pending = Promise.withResolvers<typeof linkResponse>();
		mocks.post.mockReturnValueOnce(pending.promise);
		render(Page);
		await fireEvent.input(await screen.findByLabelText(/^Username/), { target: { value: 'alice' } });
		const password = screen.getByLabelText(/^Password/) as HTMLInputElement;
		await fireEvent.input(password, { target: { value: 'original-password' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Verify and connect' }));
		expect(mocks.post).toHaveBeenNthCalledWith(2, '/api/v1/auth/providers/link',
			{ link_token: 'secret-link-ticket', username: 'alice', password: 'original-password' }, undefined, undefined,
			expect.objectContaining({ cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false }));
		expect(password.value).toBe('');
		expect(screen.queryByRole('heading', { name: 'Account connected' })).toBeNull();
		pending.resolve(linkResponse);
		expect(await screen.findByRole('heading', { name: 'Account connected' })).toBeTruthy();
		expect(screen.getByRole('link', { name: 'Sign in again' }).getAttribute('href')).toBe('/login?reauthenticate=1');
		expect(screen.queryByLabelText(/^Password/)).toBeNull();
		expect(document.body.textContent).not.toContain('secret-link-ticket');
		expect(JSON.stringify(sessionStorage)).not.toContain('secret-link-ticket');
		expect(get(auth).token).toBeNull();
		expect(mocks.goto).not.toHaveBeenCalled();
		expect(takePendingInvitationPath()).toBe(`/invitations/${'i'.repeat(32)}`);
		expect(pendingMcpConsentTicket()).toBe('m'.repeat(32));
	});

	it('clears a rejected proof password and never reports or publishes success', async () => {
		mocks.post.mockRejectedValueOnce(new ApiError(409, '', 'account_link_required', { link_token: 'ticket', domain_id: 'team' }));
		mocks.post.mockRejectedValueOnce(new ApiError(401, 'must not render submitted-password'));
		render(Page);
		await fireEvent.input(await screen.findByLabelText(/^Username/), { target: { value: 'alice' } });
		const password = screen.getByLabelText(/^Password/) as HTMLInputElement;
		await fireEvent.input(password, { target: { value: 'submitted-password' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Verify and connect' }));
		expect(await screen.findByText('The username or email address, or password, is incorrect.')).toBeTruthy();
		expect(password.value).toBe('');
		expect(document.body.textContent).not.toContain('submitted-password');
		expect(get(auth).token).toBeNull();
		expect(mocks.goto).not.toHaveBeenCalled();
	});

	it('keeps the original signed-in session while confirming external-only account attachment', async () => {
		setLoginAuth({ token: 'original-native-session', userId: 'alice', username: 'alice', identityDomainId: 'home', domainId: 'home' });
		authReady.set(true);
		mocks.post.mockRejectedValueOnce(new ApiError(409, '', 'account_link_required', { link_token: 'authenticated-ticket', domain_id: 'team' }));
		mocks.post.mockResolvedValueOnce(linkResponse);
		render(Page);
		await fireEvent.click(await screen.findByRole('button', { name: 'Approve connection as signed-in alice' }));
		expect(mocks.post).toHaveBeenNthCalledWith(2, '/api/v1/auth/providers/link/authenticated',
			{ link_token: 'authenticated-ticket' }, 'original-native-session', undefined,
			expect.objectContaining({ cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false }));
		expect(await screen.findByRole('heading', { name: 'Account connected' })).toBeTruthy();
		expect(mocks.goto).not.toHaveBeenCalled();
		expect(get(auth)).toMatchObject({ token: 'original-native-session', userId: 'alice', identityDomainId: 'home', domainId: 'home' });
		expect(screen.getByRole('link', { name: 'Sign in again' }).getAttribute('href')).toBe('/login?reauthenticate=1');
	});

	it.each([0, 503])('does not infer attachment success or replay after unconfirmed link failure %s', async (status) => {
		mocks.post.mockRejectedValueOnce(new ApiError(409, '', 'account_link_required', { link_token: 'ticket', domain_id: 'team' }));
		mocks.post.mockRejectedValueOnce(new ApiError(status, 'private-provider-error'));
		render(Page);
		await fireEvent.input(await screen.findByLabelText(/^Username/), { target: { value: 'alice' } });
		await fireEvent.input(screen.getByLabelText(/^Password/), { target: { value: 'original-password' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Verify and connect' }));
		await screen.findByRole('alert');
		expect(screen.queryByRole('heading', { name: 'Account connected' })).toBeNull();
		expect(screen.queryByLabelText(/^Password/)).toBeNull();
		expect(get(auth).token).toBeNull();
		expect(mocks.post).toHaveBeenCalledTimes(2);
		expect(mocks.goto).not.toHaveBeenCalled();
	});

	it('rejects an account-link ticket outside the pending provider registration domain', async () => {
		mocks.post.mockRejectedValueOnce(new ApiError(409, '', 'account_link_required', { link_token: 'foreign-ticket', domain_id: 'other-team' }));
		render(Page);
		await screen.findByRole('alert');
		expect(screen.queryByLabelText(/^Password/)).toBeNull();
		expect(screen.queryByRole('button', { name: 'Verify and connect' })).toBeNull();
		expect(document.body.textContent).not.toContain('foreign-ticket');
		expect(mocks.post).toHaveBeenCalledOnce(); expect(get(auth).token).toBeNull();
	});

	it.each([
		{ ...linkResponse, domain_id: 'other-domain' },
		{ ...linkResponse, provider_id: 'other-provider' },
		{ ...linkResponse, provider_id: '' },
		{ ...linkResponse, domain_name: ' ' },
		{ ...linkResponse, linked: false },
	])('rejects a link result outside the requested connection $domain_id/$provider_id/$linked', async (result) => {
		mocks.post.mockRejectedValueOnce(new ApiError(409, '', 'account_link_required', { link_token: 'ticket', domain_id: 'team' }));
		mocks.post.mockResolvedValueOnce(result);
		render(Page);
		await fireEvent.input(await screen.findByLabelText(/^Username/), { target: { value: 'alice' } });
		await fireEvent.input(screen.getByLabelText(/^Password/), { target: { value: 'original-password' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Verify and connect' }));
		await screen.findByRole('alert');
		expect(screen.queryByRole('heading', { name: 'Account connected' })).toBeNull();
		expect(get(auth).token).toBeNull();
	});

	it.each(['replacement', 'authority', 'unmount'] as const)('discards link completion after %s changes', async (change) => {
		setLoginAuth({ token: 'original-native-session', userId: 'alice', username: 'alice', identityDomainId: 'home', domainId: 'home' });
		authReady.set(true);
		const pending = Promise.withResolvers<typeof linkResponse>();
		mocks.post.mockRejectedValueOnce(new ApiError(409, '', 'account_link_required', { link_token: 'ticket', domain_id: 'team' }));
		mocks.post.mockReturnValueOnce(pending.promise);
		const rendered = render(Page);
		await fireEvent.click(await screen.findByRole('button', { name: 'Approve connection as signed-in alice' }));
		if (change === 'replacement') setLoginAuth({ token: 'bob-session', userId: 'bob', identityDomainId: 'home', domainId: 'home' });
		else if (change === 'authority') authReady.set(false);
		else rendered.unmount();
		pending.resolve(linkResponse);
		await pending.promise;
		await tick();
		expect(screen.queryByRole('heading', { name: 'Account connected' })).toBeNull();
		expect(get(auth).token).toBe(change === 'replacement' ? 'bob-session' : 'original-native-session');
		expect(mocks.goto).not.toHaveBeenCalled();
	});

	it.each(['identity', 'readiness'] as const)('clears link credentials and ignores a pending proof after same-tick %s ABA', async kind => {
		const pending = Promise.withResolvers<typeof linkResponse>();
		mocks.post.mockRejectedValueOnce(new ApiError(409, '', 'account_link_required', { link_token: 'secret-ticket', domain_id: 'team' }));
		mocks.post.mockReturnValueOnce(pending.promise);
		render(Page);
		await fireEvent.input(await screen.findByLabelText(/^Username/), { target: { value: 'private-user' } });
		await fireEvent.input(screen.getByLabelText(/^Password/), { target: { value: 'private-password' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Verify and connect' }));
		if (kind === 'identity') {
			const original = get(auth);
			auth.set({ ...original, userId: 'bob', identityDomainId: 'another-home' }); auth.set(original);
		} else {
			const original = get(authReady); authReady.set(!original); authReady.set(original);
		}
		await tick();
		expect(screen.queryByLabelText(/^Username/)).toBeNull(); expect(screen.queryByLabelText(/^Password/)).toBeNull();
		pending.resolve(linkResponse); await pending.promise; await tick();
		expect(screen.queryByRole('heading', { name: 'Account connected' })).toBeNull();
		expect(document.body.textContent).not.toMatch(/secret-ticket|private-user|private-password/);
		expect(get(auth).token).toBeNull(); expect(mocks.goto).not.toHaveBeenCalled();
	});

	it.each([
		{ ...response, identity_domain_id: undefined },
		{ ...response, domain_id: undefined },
		{ ...response, identity_domain_name: undefined },
		{ ...response, domain_id: 'team', domain_name: 'Team' },
		{ ...response, identity_domain_id: 'foreign-home' },
	])('revokes a fresh provider response with incomplete identity or foreign working scope $domain_id/$identity_domain_id', async result => {
		mocks.post.mockImplementation((path: string) => Promise.resolve(path.endsWith('/providers/callback') ? result : {}));
		render(Page);
		await waitFor(() => expect(mocks.post).toHaveBeenCalledWith('/api/v1/auth/logout', {}, response.token, undefined,
			expect.objectContaining({ cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false })));
		expect(get(auth).token).toBeNull(); expect(mocks.goto).not.toHaveBeenCalled();
	});

	it('publishes personal landing separate from account identity and provider organization origin', async () => {
		const personal = { id: 'personal', name: 'Personal', kind: 'personal' };
		mocks.post.mockResolvedValueOnce({ ...response, domain_id: personal.id, domain_name: personal.name,
			identity_domain_id: 'account', identity_domain_name: 'account', project_id: 'personal-primary', project_name: 'alice-c8f572',
			available_domains: [personal, { id: 'team', name: 'Team', kind: 'organization' }] });
		render(Page);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith('/dashboard', { replaceState: true }));
		expect(get(auth)).toMatchObject({ identityDomainId: 'account', domainId: 'personal', projectId: 'personal-primary', federated: true });
		expect(get(auth).availableDomains?.map(row => row.id)).toEqual(['personal', 'team']);
	});

	const staleSession = { token: 'stale-session', userId: 'alice', identityDomainId: 'home', domainId: 'home' };
	const callbackCalls = () => mocks.post.mock.calls.filter(([path]) => String(path).endsWith('/providers/callback'));

	it('completes login when a stale session adopted from another tab is rejected during the exchange', async () => {
		const pending = Promise.withResolvers<typeof response>();
		mocks.post.mockImplementation((path: string) => path.endsWith('/providers/callback') ? pending.promise : Promise.resolve({}));
		render(Page);
		await waitFor(() => expect(callbackCalls()).toHaveLength(1));
		auth.update(state => ({ ...state, ...staleSession }));
		clearAuth({ broadcast: false });
		pending.resolve(response);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith('/dashboard', { replaceState: true }));
		expect(get(auth).token).toBe(response.token);
		expect(mocks.post.mock.calls.some(([path]) => String(path).endsWith('/logout'))).toBe(false);
	});

	it('starts the exchange after this tab\'s own restored session is rejected', async () => {
		auth.update(state => ({ ...state, ...staleSession }));
		expect(get(authReady)).toBe(false);
		render(Page);
		await tick();
		expect(callbackCalls()).toHaveLength(0);
		clearAuth({ broadcast: false });
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith('/dashboard', { replaceState: true }));
		expect(callbackCalls()).toHaveLength(1);
		expect(get(auth).token).toBe(response.token);
	});

	it.each(['waiting', 'exchanging'] as const)('still abandons on an explicit logout while %s', async phase => {
		const pending = Promise.withResolvers<typeof response>();
		mocks.post.mockImplementation((path: string) => path.endsWith('/providers/callback') ? pending.promise : Promise.resolve({}));
		if (phase === 'waiting') auth.update(state => ({ ...state, ...staleSession }));
		render(Page);
		if (phase === 'exchanging') {
			await waitFor(() => expect(callbackCalls()).toHaveLength(1));
			auth.update(state => ({ ...state, ...staleSession }));
		}
		clearAuth();
		pending.resolve(response);
		await tick(); await tick();
		expect(callbackCalls()).toHaveLength(phase === 'waiting' ? 0 : 1);
		expect(get(auth).token).toBeNull();
		expect(mocks.goto).not.toHaveBeenCalled();
	});

	it.each(['aba', 'unmount'] as const)('revokes rather than publishing a late provider response after %s', async (kind) => {
		const pending = Promise.withResolvers<typeof response>();
		mocks.post.mockImplementation((path: string) => path.endsWith('/providers/callback') ? pending.promise : Promise.resolve({}));
		const rendered = render(Page);
		await waitFor(() => expect(mocks.post).toHaveBeenCalledOnce());
		if (kind === 'unmount') rendered.unmount();
		else {
			setLoginAuth({ token: 'new-login', userId: 'bob', identityDomainId: 'home', domainId: 'home' });
			clearAuth();
		}
		pending.resolve(response);
		await waitFor(() => expect(mocks.post).toHaveBeenCalledWith('/api/v1/auth/logout', {}, response.token, undefined, expect.objectContaining({ cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false })));
		expect(get(auth).token).toBeNull();
		expect(mocks.goto).not.toHaveBeenCalled();
	});

	// The exchange response replaces the browser's refresh cookie, so a session restored from the
	// cookie or adopted from another tab during the exchange must not discard (and log out) it.
	it.each(['restored', 'adopted-then-rotated', 'readiness'] as const)('publishes the provider session after a %s session change mid-exchange', async (kind) => {
		const pending = Promise.withResolvers<typeof response>();
		mocks.post.mockImplementation((path: string) => path.endsWith('/providers/callback') ? pending.promise : Promise.resolve({}));
		render(Page);
		await waitFor(() => expect(mocks.post).toHaveBeenCalledOnce());
		if (kind === 'readiness') { authReady.set(true); authReady.set(false); }
		else {
			setLoginAuth({ token: 'previous-session', userId: 'bob', identityDomainId: 'home', domainId: 'home' });
			authReady.set(true);
			if (kind === 'adopted-then-rotated') setLoginAuth({ token: 'previous-session-rotated', userId: 'bob', identityDomainId: 'home', domainId: 'home' });
		}
		pending.resolve(response);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith('/dashboard', { replaceState: true }));
		expect(get(auth).token).toBe(response.token);
		expect(mocks.post).not.toHaveBeenCalledWith('/api/v1/auth/logout', expect.anything(), expect.anything(), undefined, expect.anything());
		expect(screen.queryByRole('link', { name: 'Back to sign-in' })).toBeNull();
	});
});

describe('restored-session provider callback readiness', () => {
	it('waits for root verification before exchanging once and preserves invitation and MCP intent', async () => {
		setLoginAuth({ token: 'restored-session', userId: 'alice', identityDomainId: 'home', domainId: 'home' });
		authReady.set(false);
		storePendingInvitation('i'.repeat(32)); storeMcpConsentTicket('m'.repeat(32));
		const pending = Promise.withResolvers<typeof response>();
		mocks.post.mockReturnValueOnce(pending.promise);
		render(Page); await tick();
		expect(mocks.post).not.toHaveBeenCalled();
		expect(mocks.get).not.toHaveBeenCalled();
		expect(sessionStorage.getItem('afterglow-provider-callback:state')).toBeNull();
		expect(screen.getByRole('status')).toBeTruthy();
		authReady.set(true);
		await waitFor(() => expect(mocks.post).toHaveBeenCalledOnce());
		expect(mocks.post).toHaveBeenCalledWith('/api/v1/auth/providers/callback', { code: 'code', state: 'state' }, undefined, undefined, expect.objectContaining({ cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false }));
		pending.resolve(response);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith(`/invitations/${'i'.repeat(32)}`, { replaceState: true }));
		expect(get(auth).token).toBe(response.token);
		expect(takePendingInvitationPath()).toBeNull();
		expect(pendingMcpConsentTicket()).toBe('m'.repeat(32));
		expect(mocks.post).toHaveBeenCalledOnce();
		expect(mocks.get).not.toHaveBeenCalled();
	});

	it.each(['owner', 'scope', 'readiness', 'unmount'] as const)('never exchanges a waiting code after %s changes, including same-tick ABA', async kind => {
		setLoginAuth({ token: 'restored-session', userId: 'alice', identityDomainId: 'home', domainId: 'home' });
		authReady.set(false);
		const restored = get(auth);
		const rendered = render(Page); await tick();
		expect(mocks.post).not.toHaveBeenCalled();
		if (kind === 'unmount') rendered.unmount();
		else if (kind === 'readiness') { authReady.set(true); authReady.set(false); }
		else {
			auth.set({ ...restored, ...(kind === 'owner' ? { sessionId: 'replacement-session' } : { projectId: 'another-project' }) });
			auth.set(restored);
		}
		authReady.set(true); await tick();
		expect(mocks.post).not.toHaveBeenCalled();
		expect(mocks.get).not.toHaveBeenCalled();
		expect(mocks.goto).not.toHaveBeenCalled();
		expect(get(auth).token).toBe('restored-session');
		expect(screen.queryByLabelText(/^Password/)).toBeNull();
		if (kind !== 'unmount') expect(screen.getByRole('link', { name: 'Back to sign-in' }).getAttribute('href')).toBe('/login?reauthenticate=1');
	});
});

describe('provider signup approval states', () => {
	it.each(['en', 'ko', 'ja', 'zh-CN'] as const)('shows localized decisions and a fresh login without publishing tokens in %s', async locale => {
		initLocale(locale);
		for (const decision of ['pending', 'rejected'] as const) {
			for (const encoding of ['code', 'detail'] as const) {
				sessionStorage.clear();
				storePendingProviderLogin({ domainId: 'team', providerId: 'provider' });
				storePendingInvitation('i'.repeat(32)); storeMcpConsentTicket('m'.repeat(32));
				const code = `signup_approval_${decision}`;
				mocks.post.mockRejectedValueOnce(new ApiError(403, encoding === 'detail' ? code : 'private-provider-message', encoding === 'code' ? code : undefined));
				const calls = mocks.post.mock.calls.length;
				const rendered = render(Page);
				await screen.findByText(t(decision === 'pending' ? 'signup.approval.pendingTitle' : 'signup.approval.rejectedTitle'));
				const status = screen.getByRole('status');
				expect(status.textContent).toContain(t(decision === 'pending' ? 'signup.approval.pendingTitle' : 'signup.approval.rejectedTitle'));
				expect(status.textContent).toContain(t(decision === 'pending' ? 'signup.approval.providerPending' : 'signup.approval.providerRejected'));
				const fresh = screen.getByRole('link', { name: t('link.signInAgain') });
				expect(fresh.getAttribute('href')).toBe('/login?reauthenticate=1');
				await fireEvent.click(fresh);
				expect(mocks.post).toHaveBeenCalledTimes(calls + 1);
				expect(mocks.post).toHaveBeenLastCalledWith('/api/v1/auth/providers/callback', { code: 'code', state: 'state' }, undefined, undefined, expect.objectContaining({ cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false }));
				expect(get(auth).token).toBeNull();
				expect(mocks.goto).not.toHaveBeenCalled();
				expect(document.body.textContent).not.toContain('private-provider-message');
				expect(screen.queryByLabelText(t('onboarding.password'))).toBeNull();
				expect(screen.queryByText(t('callback.processing'))).toBeNull();
				expect(takePendingInvitationPath()).toBe(`/invitations/${'i'.repeat(32)}`);
				expect(pendingMcpConsentTicket()).toBe('m'.repeat(32));
				rendered.unmount();
			}
		}
	});

	it('does not replay a blocked callback when reopened, even after approval changes', async () => {
		mocks.post.mockRejectedValueOnce(new ApiError(403, '', 'signup_approval_pending'));
		const blocked = render(Page); await screen.findByText('Sign-up awaiting approval');
		blocked.unmount();
		mocks.post.mockResolvedValueOnce(response);
		render(Page);
		expect(await screen.findByText('The sign-in request expired or was not started in this browser. Sign in again.')).toBeTruthy();
		expect(mocks.post).toHaveBeenCalledOnce();
		expect(get(auth).token).toBeNull();
		expect(mocks.goto).not.toHaveBeenCalled();
	});

	it.each(['pending', 'rejected'] as const)('clears an outstanding link ticket and credentials on a %s decision', async decision => {
		mocks.post.mockRejectedValueOnce(new ApiError(409, '', 'account_link_required', { link_token: 'secret-ticket', domain_id: 'team' }));
		mocks.post.mockRejectedValueOnce(new ApiError(403, '', `signup_approval_${decision}`));
		render(Page);
		await fireEvent.input(await screen.findByLabelText(/^Username/), { target: { value: 'private-user' } });
		const password = screen.getByLabelText(/^Password/) as HTMLInputElement;
		await fireEvent.input(password, { target: { value: 'private-password' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Verify and connect' }));
		await screen.findByText(t(decision === 'pending' ? 'signup.approval.pendingTitle' : 'signup.approval.rejectedTitle'));
		expect(screen.getByRole('status').textContent).toContain(t(decision === 'pending' ? 'signup.approval.providerPending' : 'signup.approval.providerRejected'));
		expect(password.value).toBe('');
		expect(screen.queryByLabelText(/^Username/)).toBeNull();
		expect(screen.queryByRole('button', { name: 'Verify and connect' })).toBeNull();
		expect(screen.queryByText('Account connected')).toBeNull();
		expect(document.body.textContent).not.toMatch(/secret-ticket|private-password|private-user/);
		expect(get(auth).token).toBeNull(); expect(mocks.goto).not.toHaveBeenCalled();
		expect(mocks.post).toHaveBeenCalledTimes(2);
	});

	it.each(['aba', 'unmount'] as const)('does not expose a late approval decision after %s', async kind => {
		const pending = Promise.withResolvers<typeof response>(); mocks.post.mockReturnValueOnce(pending.promise);
		const rendered = render(Page); await waitFor(() => expect(mocks.post).toHaveBeenCalledOnce());
		if (kind === 'unmount') rendered.unmount();
		else {
			setLoginAuth({ token: 'new-login', userId: 'bob', identityDomainId: 'home', domainId: 'home' });
			clearAuth();
		}
		pending.reject(new ApiError(403, '', 'signup_approval_pending')); await tick();
		expect(screen.queryByText('Sign-up awaiting approval')).toBeNull();
		expect(screen.queryByText('Account connected')).toBeNull();
		expect(screen.queryByLabelText(/^Password/)).toBeNull();
		expect(get(auth).token).toBeNull();
		expect(mocks.goto).not.toHaveBeenCalled();
	});

	it('shows the provider approval decision when another session arrived mid-exchange, keeping that session', async () => {
		const pending = Promise.withResolvers<typeof response>(); mocks.post.mockReturnValueOnce(pending.promise);
		render(Page); await waitFor(() => expect(mocks.post).toHaveBeenCalledOnce());
		setLoginAuth({ token: 'new-login', userId: 'bob', identityDomainId: 'home', domainId: 'home' });
		pending.reject(new ApiError(403, '', 'signup_approval_pending'));
		await screen.findByText('Sign-up awaiting approval');
		expect(get(auth).token).toBe('new-login');
		expect(mocks.goto).not.toHaveBeenCalled();
	});

	it.each(['logout', 'scope'] as const)('revokes a late token after same-tick %s authority ABA', async kind => {
		const pending = Promise.withResolvers<typeof response>();
		mocks.post.mockImplementation((path: string) => path.endsWith('/providers/callback') ? pending.promise : Promise.resolve({}));
		const initial = false;
		const authority = kind === 'logout' ? logoutInProgress : projectSwitching;
		authority.set(initial);
		render(Page); await waitFor(() => expect(mocks.post).toHaveBeenCalledOnce());
		authority.set(!initial); authority.set(initial);
		pending.resolve(response);
		await waitFor(() => expect(mocks.post).toHaveBeenCalledWith('/api/v1/auth/logout', {}, response.token, undefined, expect.objectContaining({ cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false })));
		expect(get(auth).token).toBeNull();
		expect(screen.queryByText('Sign-up awaiting approval')).toBeNull();
		expect(mocks.goto).not.toHaveBeenCalled();
	});
});

describe('fresh provider sign-in after approval', () => {
	it('exchanges only a new provider code and resumes the preserved invitation before MCP', async () => {
		storePendingInvitation('i'.repeat(32)); storeMcpConsentTicket('m'.repeat(32));
		mocks.post.mockRejectedValueOnce(new ApiError(403, '', 'signup_approval_pending'));
		const blocked = render(Page); await screen.findByText('Sign-up awaiting approval');
		expect(get(auth).token).toBeNull();
		blocked.unmount();
		storePendingProviderLogin({ domainId: 'team', providerId: 'provider' });
		callbackPage.set({ url: new URL('http://localhost/auth/callback?code=new-code&state=new-state'), data: {} });
		mocks.post.mockResolvedValueOnce(response);
		render(Page);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith(`/invitations/${'i'.repeat(32)}`, { replaceState: true }));
		expect(mocks.post).toHaveBeenCalledTimes(2);
		expect(mocks.post).toHaveBeenNthCalledWith(2, '/api/v1/auth/providers/callback', { code: 'new-code', state: 'new-state' }, undefined, undefined, expect.objectContaining({ cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false }));
		expect(get(auth).token).toBe(response.token);
		expect(takePendingInvitationPath()).toBeNull();
		expect(pendingMcpConsentTicket()).toBe('m'.repeat(32));
	});
});

describe('administrator-reviewed provider signup', () => {
	const signup = { signup_ticket: 'private-signup-ticket', domain_id: 'team', email: 'alice@example.com', username: 'alice', provider_name: 'GitLab', expires_in: 900 };
	const required = (ticket = signup) => new ApiError(409, 'account_signup_required', 'account_signup_required', undefined, undefined, undefined, ticket);

	it('offers the signup form for an unknown verified identity and never publishes a session', async () => {
		mocks.post.mockRejectedValueOnce(required()); render(Page);
		await screen.findByRole('button', { name: t('providerSignup.sendCode') });
		expect(screen.getByRole('heading').textContent).toContain(t('providerSignup.title'));
		expect(screen.getByText('alice@example.com')).toBeTruthy(); expect(screen.getByText('alice')).toBeTruthy();
		expect(document.body.textContent).not.toContain('private-signup-ticket');
		expect(get(auth).token).toBeNull(); expect(mocks.goto).not.toHaveBeenCalled(); expect(mocks.post).toHaveBeenCalledOnce();
	});

	it('rejects a signup offer outside the pending provider origin domain', async () => {
		mocks.post.mockRejectedValueOnce(required({ ...signup, domain_id: 'foreign' }));
		render(Page); await screen.findByText(t('callback.foreignDomain'));
		expect(screen.queryByRole('button', { name: t('providerSignup.sendCode') })).toBeNull();
	});

	it.each([
		['provider_account_not_active', 403, 'callback.providerAccountNotActive'],
		['signup_email_not_allowed', 403, 'providerSignup.error.notAllowed'],
		['signup_username_invalid', 409, 'callback.signupUsernameInvalid'],
	] as const)('explains %s without offering signup', async (code, status, key) => {
		mocks.post.mockRejectedValueOnce(new ApiError(status, 'private-native-detail', code)); render(Page);
		expect((await screen.findByRole('alert')).textContent).toContain(t(key));
		expect(document.body.textContent).not.toContain('private-native-detail');
		expect(screen.queryByRole('button', { name: t('providerSignup.sendCode') })).toBeNull();
	});

	it.each([['signup_approval_pending', 'signup.approval.providerPending'], ['signup_approval_rejected', 'signup.approval.providerRejected']] as const)(
		'tells a returning applicant the decision for %s', async (code, key) => {
			mocks.post.mockRejectedValueOnce(new ApiError(403, code, code)); render(Page);
			await screen.findByText(t(key));
			expect(screen.queryByRole('button', { name: t('providerSignup.sendCode') })).toBeNull(); expect(get(auth).token).toBeNull();
		});
});

describe('Accounts provider entry confirmation', () => {
	const entry = (action: 'connect' | 'create' = 'connect') => ({ entry_token: 'private-entry-ticket', domain_id: 'team', action, email: 'alice@example.com', ...(action === 'connect' ? { username: 'canonical-alice' } : {}) });
	const required = (action: 'connect' | 'create' = 'connect') => new ApiError(409, 'account_entry_required', 'account_entry_required', undefined, entry(action));
	const submitLabel = (action: 'connect' | 'create') => t(action === 'connect' ? 'entry.connect' : 'entry.create');

	it.each(['connect', 'create'] as const)('waits for explicit %s confirmation and publishes normal login using only the sealed ticket and action', async action => {
		storePendingInvitation('i'.repeat(32)); storeMcpConsentTicket('m'.repeat(32));
		mocks.post.mockRejectedValueOnce(required(action));
		const pending = Promise.withResolvers<typeof response>(); mocks.post.mockReturnValueOnce(pending.promise);
		render(Page);
		const confirm = await screen.findByRole('button', { name: submitLabel(action) });
		expect(screen.getByText('alice@example.com')).toBeTruthy();
		if (action === 'connect') expect(screen.getByText('canonical-alice')).toBeTruthy();
		else expect(screen.getByText(t('entry.createDescription'))).toBeTruthy();
		expect(screen.queryByRole('textbox')).toBeNull(); expect(screen.queryByLabelText(/^Password/)).toBeNull();
		expect(screen.queryByRole('button', { name: submitLabel(action === 'connect' ? 'create' : 'connect') })).toBeNull();
		expect(mocks.post).toHaveBeenCalledOnce(); expect(get(auth).token).toBeNull();
		expect(document.body.textContent).not.toContain('private-entry-ticket');
		expect(JSON.stringify(sessionStorage)).not.toContain('private-entry-ticket');
		expect(JSON.stringify(localStorage)).not.toContain('private-entry-ticket');
		expect(location.href).not.toContain('private-entry-ticket');
		await fireEvent.click(confirm); await fireEvent.click(confirm);
		expect(mocks.post).toHaveBeenCalledTimes(2);
		expect(mocks.post).toHaveBeenNthCalledWith(2, '/api/v1/auth/providers/entry', { entry_token: 'private-entry-ticket', action }, undefined, undefined,
			expect.objectContaining({ cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false }));
		expect(get(auth).token).toBeNull(); expect(mocks.goto).not.toHaveBeenCalled();
		pending.resolve(response);
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith(`/invitations/${'i'.repeat(32)}`, { replaceState: true }));
		expect(get(auth)).toMatchObject({ token: response.token, userId: response.user_id, identityDomainId: 'home', federated: true });
		expect(screen.queryByRole('button', { name: submitLabel(action) })).toBeNull();
		expect(pendingMcpConsentTicket()).toBe('m'.repeat(32));
	});

	it.each(['connect', 'create'] as const)('cancels %s without exchanging the entry ticket or replaying the callback', async action => {
		mocks.post.mockRejectedValueOnce(required(action));
		const rendered = render(Page); await screen.findByRole('button', { name: submitLabel(action) });
		await fireEvent.click(screen.getByRole('link', { name: t('common.backToLogin') }));
		expect(screen.queryByText('alice@example.com')).toBeNull(); expect(mocks.post).toHaveBeenCalledOnce();
		expect(get(auth).token).toBeNull();
		rendered.unmount(); render(Page);
		await screen.findByText(t('callback.invalidState'));
		expect(mocks.post).toHaveBeenCalledOnce();
	});

	it.each(['replacement', 'readiness', 'logout', 'scope', 'identity-aba', 'readiness-aba', 'cancel', 'unmount'] as const)('revokes a stale entry success after %s without replacing current authority', async kind => {
		mocks.post.mockRejectedValueOnce(required());
		const pending = Promise.withResolvers<typeof response>(); mocks.post.mockReturnValueOnce(pending.promise);
		const rendered = render(Page);
		await fireEvent.click(await screen.findByRole('button', { name: submitLabel('connect') }));
		if (kind === 'replacement') setLoginAuth({ token: 'replacement-session', userId: 'bob', identityDomainId: 'home', domainId: 'home' });
		else if (kind === 'readiness') authReady.set(!get(authReady));
		else if (kind === 'logout') logoutInProgress.set(true);
		else if (kind === 'scope') projectSwitching.set(true);
		else if (kind === 'identity-aba') { const original = get(auth); auth.set({ ...original, userId: 'bob' }); auth.set(original); }
		else if (kind === 'readiness-aba') { const original = get(authReady); authReady.set(!original); authReady.set(original); }
		else if (kind === 'cancel') await fireEvent.click(screen.getByRole('link', { name: t('common.backToLogin') }));
		else rendered.unmount();
		pending.resolve(response);
		await waitFor(() => expect(mocks.post).toHaveBeenCalledWith('/api/v1/auth/logout', {}, response.token, undefined, expect.objectContaining({ replayOnUnauthorized: false, suppressAuthRedirect: true, cache: 'no-store' })));
		expect(get(auth).token).toBe(kind === 'replacement' ? 'replacement-session' : null);
		expect(screen.queryByText('alice@example.com')).toBeNull(); expect(screen.queryByText('canonical-alice')).toBeNull();
		expect(mocks.goto).not.toHaveBeenCalled();
	});

	it('clears a waiting confirmation on owner loss without posting entry', async () => {
		mocks.post.mockRejectedValueOnce(required()); render(Page);
		await screen.findByRole('button', { name: submitLabel('connect') });
		setLoginAuth({ token: 'replacement-session', userId: 'bob', identityDomainId: 'home', domainId: 'home' }); await tick();
		expect(screen.queryByRole('button', { name: submitLabel('connect') })).toBeNull();
		expect(screen.queryByText('alice@example.com')).toBeNull(); expect(mocks.post).toHaveBeenCalledOnce();
	});

	it.each(['connect', 'create'] as const)('does not retry an uncertain %s outcome', async action => {
		mocks.post.mockRejectedValueOnce(required(action)); mocks.post.mockRejectedValueOnce(new ApiError(503, 'private-entry-ticket'));
		render(Page); await fireEvent.click(await screen.findByRole('button', { name: submitLabel(action) }));
		await screen.findByText(t('callback.unavailable'));
		expect(screen.queryByRole('button', { name: submitLabel(action) })).toBeNull();
		expect(mocks.post).toHaveBeenCalledTimes(2); expect(get(auth).token).toBeNull();
		expect(document.body.textContent).not.toContain('private-entry-ticket');
	});

	it.each(['pending', 'rejected'] as const)('preserves the signup %s decision after entry confirmation', async decision => {
		mocks.post.mockRejectedValueOnce(required('create')); mocks.post.mockRejectedValueOnce(new ApiError(403, '', `signup_approval_${decision}`));
		render(Page); await fireEvent.click(await screen.findByRole('button', { name: submitLabel('create') }));
		await screen.findByText(t(decision === 'pending' ? 'signup.approval.pendingTitle' : 'signup.approval.rejectedTitle'));
		expect(screen.queryByText('alice@example.com')).toBeNull(); expect(screen.queryByRole('button', { name: submitLabel('create') })).toBeNull();
		expect(get(auth).token).toBeNull(); expect(mocks.goto).not.toHaveBeenCalled();
	});

	it.each([
		['native_binding_conflict', 'callback.nativeBindingConflict'], ['account_email_conflict', 'callback.accountEmailConflict'],
		['account_changed', 'callback.accountChanged'], ['account_ambiguous', 'callback.accountAmbiguous'],
		['account_disabled', 'callback.accountDisabled'], ['invalid_entry_action', 'callback.accountChanged'],
	] as const)('shows the specific %s conflict, not provider settings changed', async (code, key) => {
		mocks.post.mockRejectedValueOnce(required()); mocks.post.mockRejectedValueOnce(new ApiError(409, 'private-native-detail', code));
		render(Page); await fireEvent.click(await screen.findByRole('button', { name: submitLabel('connect') }));
		expect((await screen.findByRole('alert')).textContent).toContain(t(key));
		expect(document.body.textContent).not.toContain(t('callback.providerChanged'));
		expect(document.body.textContent).not.toContain('private-native-detail');
		expect(screen.queryByRole('button', { name: submitLabel('connect') })).toBeNull(); expect(get(auth).token).toBeNull();
	});

	it.each(['unknown_conflict', undefined])('does not describe an unknown 409 as provider changed (%s)', async code => {
		mocks.post.mockRejectedValueOnce(new ApiError(409, 'private-native-detail', code)); render(Page);
		expect((await screen.findByRole('alert')).textContent).toContain(t('callback.failed', { status: 409 }));
		expect(document.body.textContent).not.toContain(t('callback.providerChanged'));
	});

	it('rejects an entry outside the pending provider origin domain', async () => {
		mocks.post.mockRejectedValueOnce(new ApiError(409, '', 'account_entry_required', undefined, { ...entry(), domain_id: 'foreign' }));
		render(Page); await screen.findByText(t('callback.foreignDomain'));
		expect(screen.queryByText('alice@example.com')).toBeNull(); expect(mocks.post).toHaveBeenCalledOnce();
	});

	it.each(['en', 'ko', 'ja', 'zh-CN', 'bn', 'ms', 'nb', 'sw', 'vi'] as const)('uses localized connect confirmation without credentials in %s', async locale => {
		initLocale(locale); mocks.post.mockRejectedValueOnce(required()); render(Page);
		await screen.findByRole('button', { name: submitLabel('connect') });
		expect(screen.getByRole('heading').textContent).toContain(t('entry.connectTitle'));
		expect(screen.getByText(t('entry.connectDescription'))).toBeTruthy();
		expect(screen.queryByRole('textbox')).toBeNull(); expect(screen.queryByLabelText(t('onboarding.password'))).toBeNull();
		expect(mocks.post).toHaveBeenCalledOnce();
	});

	it.each(['connect', 'create'] as const)('requires explicit %s confirmation for a disclosed legacy GitLab transfer', async action => {
		mocks.post.mockRejectedValueOnce(new ApiError(409, '', 'account_entry_required', undefined, { ...entry(action), transfer_existing: true }));
		mocks.post.mockResolvedValueOnce(response); render(Page);
		const confirm = await screen.findByRole('button', { name: submitLabel(action) });
		expect(screen.getByText(t('entry.transferExisting'))).toBeTruthy();
		expect(mocks.post).toHaveBeenCalledOnce(); expect(screen.queryByRole('textbox')).toBeNull();
		await fireEvent.click(confirm);
		expect(mocks.post).toHaveBeenNthCalledWith(2, '/api/v1/auth/providers/entry', { entry_token: 'private-entry-ticket', action }, undefined, undefined,
			expect.objectContaining({ cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false }));
		await waitFor(() => expect(get(auth).token).toBe(response.token));
	});

	it('does not transfer a legacy connection when confirmation is declined', async () => {
		mocks.post.mockRejectedValueOnce(new ApiError(409, '', 'account_entry_required', undefined, { ...entry(), transfer_existing: true }));
		render(Page); await screen.findByText(t('entry.transferExisting'));
		await fireEvent.click(screen.getByRole('link', { name: t('common.backToLogin') }));
		expect(mocks.post).toHaveBeenCalledOnce(); expect(get(auth).token).toBeNull();
		expect(screen.queryByText(t('entry.transferExisting'))).toBeNull();
	});
});

describe('one-use callback semantic observations', () => {
	const context = Object.freeze({ segmentId: 'anonymous-segment', actionId: 'callback-action' });

	it('carries explicit context but never waits for diagnostic DOM completion before publishing an issued session', async () => {
		mocks.experienceBegin.mockReturnValue(context);
		mocks.experienceApplied.mockReturnValue(new Promise<void>(() => {}));
		render(Page);
		await waitFor(() => expect(get(auth).token).toBe(response.token));
		expect(mocks.post).toHaveBeenCalledWith('/api/v1/auth/providers/callback', { code: 'code', state: 'state' }, undefined, undefined,
			expect.objectContaining({ experience: context, replayOnUnauthorized: false, cache: 'no-store' }));
		expect(mocks.experienceApplied).toHaveBeenCalled();
		expect(mocks.experienceBegin).toHaveBeenLastCalledWith('auth', 'auth.callback');
		expect(mocks.goto).toHaveBeenCalledWith('/dashboard', { replaceState: true });
	});

	it('formats a late error in the actual current locale without re-exchanging a pending one-use code', async () => {
		mocks.experienceBegin.mockReturnValue(context);
		const pending = Promise.withResolvers<never>();
		mocks.post.mockReturnValueOnce(pending.promise);
		render(Page);
		await waitFor(() => expect(mocks.post).toHaveBeenCalledOnce());
		initLocale('ko'); await tick();
		expect(mocks.post).toHaveBeenCalledOnce();
		pending.reject(new ApiError(503, 'private-provider-text'));
		await screen.findByRole('alert');
		expect(mocks.experienceMessage).toHaveBeenCalledWith(context,
			expect.objectContaining({ key: 'domain-auth:callback.unavailable', locale: 'ko', restoration: 'restored' }));
		expect(JSON.stringify(mocks.experienceMessage.mock.calls)).not.toContain('private-provider-text');
		expect(mocks.post).toHaveBeenCalledOnce();
	});

	it('observes an actual ABA discard without applying or relabelling the issued session', async () => {
		mocks.experienceBegin.mockReturnValue(context);
		const pending = Promise.withResolvers<typeof response>();
		mocks.post.mockImplementation((path: string) => path.endsWith('/providers/callback') ? pending.promise : Promise.resolve({}));
		render(Page);
		await waitFor(() => expect(mocks.post).toHaveBeenCalledOnce());
		logoutInProgress.set(true); logoutInProgress.set(false);
		pending.resolve(response);
		await waitFor(() => expect(mocks.post).toHaveBeenCalledWith('/api/v1/auth/logout', {}, response.token, undefined,
			expect.objectContaining({ replayOnUnauthorized: false })));
		expect(mocks.experienceDiscarded).toHaveBeenCalledWith(context, 'stale');
		expect(mocks.experienceApplied).not.toHaveBeenCalled();
		expect(get(auth).token).toBeNull();
		expect(mocks.goto).not.toHaveBeenCalled();
	});
});

describe('provider second factor', () => {
	const challenge = (value: string, wrong = false) => new ApiError(wrong ? 403 : 401, '', wrong ? 'second_factor_invalid' : 'second_factor_required', undefined, undefined, undefined, undefined, { secondFactorTicket: value });
	async function verify(code: string) {
		await fireEvent.input(await screen.findByLabelText(/^Authenticator code/), { target: { value: code } });
		await fireEvent.click(screen.getByRole('button', { name: 'Verify code' }));
	}
	it('replaces a consumed wrong-code ticket and finishes with the replacement', async () => {
		mocks.post.mockRejectedValueOnce(challenge('demo-first')).mockRejectedValueOnce(challenge('demo-next', true)).mockResolvedValueOnce(response);
		render(Page);
		await verify('123456');
		expect(await screen.findByText('The code is incorrect or has already been used.')).toBeTruthy();
		expect(mocks.goto).not.toHaveBeenCalled();
		await verify('654321');
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith('/dashboard', { replaceState: true }));
		expect(mocks.post.mock.calls.slice(1).map(call => call.slice(0, 2))).toEqual([
			['/api/v1/auth/providers/second-factor', { ticket: 'demo-first', code: '123456' }],
			['/api/v1/auth/providers/second-factor', { ticket: 'demo-next', code: '654321' }],
		]);
		expect(JSON.stringify(sessionStorage)).not.toContain('demo-next');
	});
	it('continues an entry challenge even if a peer session is rejected', async () => {
		const entry = { entry_token: 'demo-entry', action: 'connect' as const, email: 'alice@example.test', username: 'alice', domain_id: 'team' };
		mocks.post.mockRejectedValueOnce(new ApiError(409, '', 'account_entry_required', undefined, entry))
			.mockRejectedValueOnce(challenge('demo-entry-factor')).mockResolvedValueOnce(response);
		render(Page);
		await fireEvent.click(await screen.findByRole('button', { name: t('entry.connect') }));
		await screen.findByLabelText(/^Authenticator code/);
		setLoginAuth({ token: 'demo-stale-peer', userId: 'alice', domainId: 'home', projectId: 'default-home' });
		clearAuth({ broadcast: false });
		await verify('123456');
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith('/dashboard', { replaceState: true }));
		expect(mocks.post.mock.calls[2].slice(0, 2)).toEqual(['/api/v1/auth/providers/second-factor', { ticket: 'demo-entry-factor', code: '123456' }]);
	});
	it('offers a fresh login when the ticket expires', async () => {
		mocks.post.mockRejectedValueOnce(challenge('demo-first')).mockRejectedValueOnce(new ApiError(401, '', 'second_factor_ticket_invalid'));
		render(Page);
		await verify('123456');
		expect(await screen.findByText(/This verification step has expired/)).toBeTruthy();
		expect(screen.queryByLabelText(/^Authenticator code/)).toBeNull();
		expect(screen.getByRole('link', { name: t('common.backToLogin') }).getAttribute('href')).toBe('/login?reauthenticate=1');
	});
});
