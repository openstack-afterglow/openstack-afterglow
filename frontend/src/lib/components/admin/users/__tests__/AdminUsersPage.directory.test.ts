import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { get, writable } from 'svelte/store';
import type * as Reactivity from 'svelte/reactivity';
import { SvelteURL } from 'svelte/reactivity';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DirectoryRole, DirectoryUser, UserDirectory } from '$lib/types/adminDirectory';

const viewport = vi.hoisted(() => ({ desktop: true }));
vi.mock('svelte/reactivity', async importOriginal => ({ ...await importOriginal<typeof Reactivity>(), MediaQuery: class { get current() { return viewport.desktop; } } }));
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'admin-token', userId: 'admin', sessionId: 'session-a', identityDomainId: 'default', domainId: 'default', projectId: 'admin-project', isSystemAdmin: true, roles: [] }),
	authReady: writable(true), projectSwitching: writable(false), logoutInProgress: writable(false),
}));
const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn(), goto: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: mocks, ApiError }));
vi.mock('$app/navigation', () => ({ goto: mocks.goto }));
vi.mock('$lib/tutorial/engine', () => ({ startTour: vi.fn(), isTourActive: () => false, onTourActivityChange: () => () => {} }));
vi.mock('$lib/utils/autoRefresh.svelte', () => ({ createAutoRefresh: () => ({ active: false, intervalSeconds: 60, intervalOptions: [30, 60] }) }));

import { page } from '$app/state';
import { auth } from '$lib/stores/auth';
import { ApiError } from '$lib/api/errors';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { t } from '$lib/i18n/ns/admin-identity';
import { t as tc } from '$lib/i18n/ns/common';
import { t as td } from '$lib/i18n/ns/domain-admin';
import Route from '../../../../../routes/admin/users/+page.svelte';

const initialAuth = get(auth);
const role = (name: string, marks: Partial<DirectoryRole> = {}): DirectoryRole => ({ name, targets: 1, direct: true, group: false, inherited: false, ...marks });
const user = (id: string, marks: Partial<DirectoryUser> = {}): DirectoryUser => ({
	id, name: id, email: `${id}@example.test`, enabled: true, domain_id: 'domain-a', default_project_id: null,
	roles: { system: [], domain: [], project: [] }, creation_path: 'unknown', creation_provider: null,
	created_at: null, created_at_source: null, created_after: null, ...marks,
});
const oldest = user('user-old', { name: 'alice', created_at: '2026-01-01T00:00:00+00:00', created_at_source: 'record', creation_path: 'email_signup', roles: { system: [], domain: [role('manager')], project: [role('member', { targets: 3 })] } });
const newest = user('user-new', { name: 'alice', domain_id: 'domain-b', created_at: '2026-12-01T00:00:00+00:00', created_at_source: 'record', creation_path: 'oidc', creation_provider: 'corp-idp', roles: { system: [role('admin', { direct: false, group: true })], domain: [], project: [role('reader', { direct: false, inherited: true, targets: 0 })] } });
const estimated = user('user-estimated', { name: 'carol', enabled: false, created_at: '2026-06-01T00:00:00+00:00', created_at_source: 'first_activity' });
const undated = user('user-undated', { name: 'dave', domain_id: 'domain-b', creation_path: 'service_account' });

let answer: UserDirectory;
const directory = (items: DirectoryUser[], marks: Partial<UserDirectory> = {}): UserDirectory => ({
	items, total: items.length, complete: true, roles_unchecked: [], creation_unchecked: false,
	domains: [
		{ id: 'domain-a', name: 'Tenant A', enabled: true, kind: 'organization' },
		{ id: 'domain-b', name: 'Tenant B', enabled: true, kind: 'organization' },
		{ id: 'domain-empty', name: 'Empty tenant', enabled: true, kind: 'organization' },
	],
	domains_complete: true, ...marks,
});
const shown = () => [...document.querySelectorAll('tbody tr')].map(row => row.querySelector('td[title]:last-of-type')?.getAttribute('title') ?? [...row.querySelectorAll('td[title]')].at(-1)!.getAttribute('title'));
const results = () => screen.getByTestId('admin-users-results').textContent;
const listingReads = () => mocks.get.mock.calls.filter(([path]) => path === '/api/v1/admin/users/directory').length;
async function loaded() { await waitFor(() => expect(document.querySelectorAll('tbody tr').length).toBeGreaterThan(0)); }
async function openFilter(column: string) {
	const name = tc('table.filterColumn', { column });
	// The header control comes after the narrow-screen duplicate above the table.
	await fireEvent.click(within(document.querySelector('thead') as HTMLElement).getByRole('button', { name }));
	return within(await screen.findByRole('dialog', { name }));
}
async function keepOnly(column: string, value: string) {
	const filter = await openFilter(column);
	const reset = filter.getByRole<HTMLButtonElement>('button', { name: tc('table.resetFilter') });
	if (!reset.disabled) await fireEvent.click(reset);
	await fireEvent.click(filter.getByRole('checkbox', { name: value }));
	await fireEvent.click(filter.getByRole('button', { name: tc('actions.close') }));
}
const optionNames = (filter: ReturnType<typeof within>) => filter.getAllByRole('checkbox').map((item: HTMLElement) => item.getAttribute('aria-label'));

beforeEach(() => {
	vi.resetAllMocks(); initLocale('en'); viewport.desktop = true;
	auth.set({ ...initialAuth });
	const url = new SvelteURL('http://localhost/admin/users');
	Object.assign(page, { url });
	mocks.goto.mockImplementation(async (next: URL) => { url.search = next.search; });
	answer = directory([oldest, estimated, undated, newest]);
	mocks.get.mockImplementation(async (path: string) => {
		if (path === '/api/v1/admin/users/directory') return answer;
		if (path.startsWith('/api/v1/admin/users/activity?')) return [];
		if (path.includes('/sessions?')) return { sessions: [], count: 0 };
		if (path.includes('/permissions?')) return { items: [], count: 0 };
		if (path.includes('/managers')) return { items: [], roles: [] };
		return {};
	});
});
afterEach(() => { cleanup(); initLocale('ko'); });

describe('users of every domain', () => {
	it('opens without a domain choice, lists every domain with its name, newest first and unknown dates last', async () => {
		render(Route); await loaded();
		expect(shown()).toEqual(['user-new', 'user-estimated', 'user-old', 'user-undated']);
		expect(screen.queryByText(td('scope.required'))).toBeNull();
		expect(listingReads()).toBe(1);
		expect(mocks.get.mock.calls.every(([path]) => !String(path).includes('domain_id'))).toBe(true);
		expect(results()).toBe('4 of 4 users');
		const twins = screen.getAllByRole('button', { name: 'alice' }).map(button => button.closest('tr')!);
		expect(twins.map(row => within(row).getByText(/^Tenant /).textContent)).toEqual(['Tenant B', 'Tenant A']);
	});

	it('marks estimated, unknown and observed dates and names the creation path with its provider', async () => {
		answer = directory([newest, estimated, undated, user('user-seen', { created_at: '2026-11-02T00:00:00+00:00', created_after: '2026-11-01T00:00:00+00:00', created_at_source: 'observed', creation_path: 'keystone' })]);
		render(Route); await loaded();
		const row = (id: string) => within(document.querySelector(`tbody td[title="${id}"]`)!.closest('tr')!);
		expect(row('user-new').getByText('OIDC signup (corp-idp)')).toBeTruthy();
		expect(row('user-new').queryByText(/Estimate/)).toBeNull();
		expect(row('user-estimated').getByText('Estimate: first activity')).toBeTruthy();
		expect(row('user-undated').getAllByText('Unknown')).toHaveLength(1);
		expect(row('user-undated').getByText('Service account')).toBeTruthy();
		expect(row('user-seen').getByText('Created directly in Keystone')).toBeTruthy();
		expect(row('user-seen').getByText(/^Created between .+ and .+$/)).toBeTruthy();
	});

	it('filters by domain through the table, keeps empty domains selectable and shares the filter in the address', async () => {
		render(Route); await loaded();
		const filter = await openFilter('Domain');
		expect(optionNames(filter)).toEqual(['Empty tenant', 'Tenant A', 'Tenant B']);
		await fireEvent.click(filter.getByRole('button', { name: tc('actions.close') }));
		await keepOnly('Domain', 'Tenant B');
		expect(shown()).toEqual(['user-new', 'user-undated']);
		expect(results()).toBe('2 of 4 users');
		await waitFor(() => expect(page.url.searchParams.get('domain_id')).toBe('domain-b'));
		// Filtering never asks the directory again; only the change log follows the domain.
		expect(listingReads()).toBe(1);
		await waitFor(() => expect(mocks.get.mock.calls.at(-1)![0]).toBe('/api/v1/admin/users/activity?limit=10&domain_id=domain-b'));
	});

	it('turns a link that names a domain into the filter and follows a changed address', async () => {
		;(page.url as URL).search = '?domain_id=domain-a';
		render(Route); await loaded();
		expect(shown()).toEqual(['user-estimated', 'user-old']);
		expect(mocks.goto).not.toHaveBeenCalled();
		;(page.url as URL).search = ''; await tick();
		expect(shown()).toHaveLength(4);
	});

	it('distinguishes domains that share one name', async () => {
		answer = { ...answer, domains: [{ id: 'domain-a', name: 'Tenant', enabled: true }, { id: 'domain-b', name: 'Tenant', enabled: true }] };
		render(Route); await loaded();
		const filter = await openFilter('Domain');
		expect(optionNames(filter)).toEqual(['Tenant (domain-a)', 'Tenant (domain-b)']);
	});

	it('shows and filters roles of each scope, with group and inherited grants marked', async () => {
		render(Route); await loaded();
		const row = within(screen.getAllByRole('button', { name: 'alice' })[0].closest('tr')!);
		expect(row.getByText('admin · group')).toBeTruthy();
		expect(row.getByText('reader · inherited')).toBeTruthy();
		expect(screen.getByText('member 3 places')).toBeTruthy();
		await keepOnly('System roles', 'admin');
		expect(shown()).toEqual(['user-new']);
		await fireEvent.click(within(document.querySelector('thead') as HTMLElement).getByRole('button', { name: tc('table.filterColumn', { column: 'System roles' }) }));
		await fireEvent.click(screen.getByRole('button', { name: tc('table.resetFilter') }));
		await fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
		await keepOnly('Domain roles', 'manager');
		expect(shown()).toEqual(['user-old']);
	});

	it('combines the project role, creation path and status filters over the whole list', async () => {
		render(Route); await loaded();
		await keepOnly('Project roles', 'No role');
		expect(shown()).toEqual(['user-estimated', 'user-undated']);
		await keepOnly('Created through', 'Service account');
		expect(shown()).toEqual(['user-undated']);
		await keepOnly('Status', 'Enabled');
		expect(shown()).toEqual(['user-undated']);
	});

	it('says that roles could not be checked and never claims "no role" for an unreadable scope', async () => {
		answer = directory([oldest, undated], { roles_unchecked: ['project'], creation_unchecked: true });
		render(Route); await loaded();
		expect(screen.getByText(/^Some roles could not be checked: Project roles\./)).toBeTruthy();
		expect(screen.getByText(t('userOrigin.uncheckedNotice'))).toBeTruthy();
		const known = within(document.querySelector('td[title="user-old"]')!.closest('tr')!);
		const unknown = within(document.querySelector('td[title="user-undated"]')!.closest('tr')!);
		expect(known.getByText('Only partly checked')).toBeTruthy();
		expect(unknown.getByText('Could not be checked')).toBeTruthy();
		// The two scopes that were read completely still answer.
		expect(unknown.getAllByText('No role')).toHaveLength(2);
		const filter = await openFilter('Project roles');
		expect(optionNames(filter)).toEqual(['Could not be checked', 'member']);
	});

	it('warns when Keystone cut the listing or the domain names', async () => {
		answer = directory([oldest], { complete: false, domains_complete: false, domains: [] });
		render(Route); await loaded();
		expect(screen.getByText(t('directory.incomplete'))).toBeTruthy();
		expect(screen.getByText(t('directory.domainsIncomplete'))).toBeTruthy();
		expect(screen.getByRole('cell', { name: 'domain-a' })).toBeTruthy();
	});

	it('searches, filters and counts all of several thousand users, not the visible page', async () => {
		const many = Array.from({ length: 5000 }, (_, index) => user(`bulk-${String(index).padStart(5, '0')}`, {
			domain_id: index % 5 ? 'domain-a' : 'domain-b', created_at: new Date(Date.UTC(2026, 0, 1) + index * 60_000).toISOString(), created_at_source: 'record',
			roles: { system: [], domain: [], project: [role(index % 1000 ? 'member' : 'auditor')] },
		}));
		answer = directory(many);
		render(Route); await loaded();
		expect(results()).toBe('5,000 of 5,000 users');
		expect(shown()[0]).toBe('bulk-04999');
		expect(shown()).toHaveLength(20);
		const nameFilter = await openFilter(t('userTable.name'));
		await fireEvent.input(nameFilter.getByRole('searchbox'), { target: { value: '^bulk-00000$' } });
		await fireEvent.click(nameFilter.getByRole('checkbox', { name: 'bulk-00000' }));
		await waitFor(() => expect(shown()).toEqual(['bulk-00000']));
		await fireEvent.click(nameFilter.getByRole('button', { name: tc('table.resetFilter') }));
		await fireEvent.click(nameFilter.getByRole('button', { name: tc('actions.close') }));
		await waitFor(() => expect(shown()).toHaveLength(20));
		await keepOnly('Project roles', 'auditor');
		expect(shown()).toEqual(['bulk-04000', 'bulk-03000', 'bulk-02000', 'bulk-01000', 'bulk-00000']);
		await keepOnly('Domain', 'Tenant B');
		expect(results()).toBe('5 of 5,000 users');
		expect(listingReads()).toBe(1);
	}, 30_000);
});

describe('changes name the domain of their target', () => {
	it('updates each same-name user under that user\'s own domain', async () => {
		mocks.patch.mockResolvedValue({});
		render(Route); await loaded();
		await fireEvent.click(screen.getAllByRole('button', { name: 'alice' })[0]);
		await screen.findByRole('heading', { name: t('userEdit.title') });
		await fireEvent.click(screen.getByRole('button', { name: t('userEdit.update') }));
		await waitFor(() => expect(mocks.patch).toHaveBeenCalledOnce());
		expect(mocks.patch.mock.calls[0][0]).toBe('/api/v1/admin/users/user-new?domain_id=domain-b');
	});

	it('creates in the domain chosen in the dialog and shows that domain when another one was filtered', async () => {
		;(page.url as URL).search = '?domain_id=domain-a';
		const created = user('user-created', { name: 'erin', domain_id: 'domain-b', created_at: '2026-12-20T00:00:00+00:00', created_at_source: 'record' });
		mocks.post.mockImplementation(async () => {
			answer = directory([...answer.items, created]);
			return { user_id: created.id, domain_id: 'domain-b', identity_domain_id: 'domain-b', identity_domain_name: 'Tenant B', personal_domain_id: null, personal_project_id: null, personal_project_name: null, personal_project_deferred: true };
		});
		render(Route); await loaded();
		await fireEvent.click(document.querySelector('[data-tour="admin-users-create-open"]')!);
		const target = document.getElementById('admin-user-create-domain')!;
		expect(target.textContent).toContain('Tenant A');
		await fireEvent.click(target);
		await fireEvent.click(screen.getByRole('option', { name: /Tenant B/ }));
		await fireEvent.input(document.getElementById('admin-user-create-name')!, { target: { value: 'erin' } });
		await fireEvent.input(document.getElementById('admin-user-create-email')!, { target: { value: 'erin@example.test' } });
		await fireEvent.input(document.querySelector('input[type="password"]')!, { target: { value: 'not-persisted-secret' } });
		await fireEvent.click(screen.getByRole('button', { name: t('userCreate.create') }));
		await waitFor(() => expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/api/v1/admin/users', expect.objectContaining({ domain_id: 'domain-b', name: 'erin' }), 'admin-token', 'admin-project', { replayOnUnauthorized: false }));
		await waitFor(() => expect(shown()).toEqual(['user-created', 'user-new', 'user-undated']));
	});
});

describe('access', () => {
	it.each([{ isSystemAdmin: false }, { isSystemAdmin: false, isDomainManager: true }])('requests nothing for a caller who is no system administrator (%o)', async state => {
		auth.set({ ...initialAuth, ...state } as never);
		render(Route); await tick();
		expect(screen.getByText(td('scope.denied'))).toBeTruthy();
		expect(mocks.get).not.toHaveBeenCalled();
	});

	it('removes the listing as soon as the role is lost', async () => {
		render(Route); await loaded();
		auth.set({ ...initialAuth, isSystemAdmin: false }); await tick();
		expect(document.querySelectorAll('tbody tr')).toHaveLength(0);
		expect(screen.getByText(td('scope.denied'))).toBeTruthy();
	});

	it('finishes a pending listing when the bearer is renewed for the same caller', async () => {
		const pending = Promise.withResolvers<UserDirectory>();
		mocks.get.mockImplementation(async (path: string) => (path.endsWith('/directory') ? pending.promise : []));
		render(Route); await tick();
		auth.update(state => ({ ...state, token: 'bearer-2' }));
		pending.resolve(answer);
		await loaded();
		expect(listingReads()).toBe(1);
		expect(results()).toBe('4 of 4 users');
	});

	it('shows a failed listing as an error, not as an empty directory', async () => {
		mocks.get.mockImplementation(async (path: string) => { if (path.endsWith('/directory')) throw new ApiError(503, 'Identity is unavailable'); return []; });
		render(Route);
		expect(await screen.findByText('Identity is unavailable')).toBeTruthy();
		expect(screen.queryByTestId('admin-users-results')).toBeNull();
		expect(screen.queryByText(tc('table.noMatches'))).toBeNull();
	});
});
