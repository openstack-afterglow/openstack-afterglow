import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { get, writable } from 'svelte/store';
import type * as Reactivity from 'svelte/reactivity';
import { SvelteURL } from 'svelte/reactivity';
import type { DirectoryProject, ProjectDirectory } from '$lib/types/adminDirectory';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn(), prefetch: vi.fn(), goto: vi.fn() }));
vi.mock('svelte/reactivity', async importOriginal => ({ ...await importOriginal<typeof Reactivity>(), MediaQuery: class { get current() { return true; } } }));
vi.mock('$lib/api/client', () => ({ api: mocks, ApiError }));
vi.mock('$app/navigation', () => ({ goto: mocks.goto }));
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'token', projectId: 'project', userId: 'actor', sessionId: 'session', domainId: 'domain-a', isSystemAdmin: true }),
	authReady: writable(true), projectSwitching: writable(false), logoutInProgress: writable(false), isMockAuthActive: () => false,
}));
vi.mock('$lib/utils/autoRefresh.svelte', () => ({ createAutoRefresh: () => ({ active: false, intervalSeconds: 60, intervalOptions: [30, 60] }) }));

import { page } from '$app/state';
import { ApiError } from '$lib/api/errors';
import { auth, authReady, projectSwitching, logoutInProgress } from '$lib/stores/auth';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { t as tc } from '$lib/i18n/ns/common';
import { t } from '$lib/i18n/ns/admin-identity';
import { t as td } from '$lib/i18n/ns/domain-admin';
import Route from '../+page.svelte';

const initialAuth = get(auth);
const LISTING = '/api/v1/admin/projects/directory';
const project = (id: string, marks: Partial<DirectoryProject> = {}): DirectoryProject => ({ id, name: id, description: '', enabled: true, domain_id: 'domain-a', created_at: null, ...marks });
const directory = (items: DirectoryProject[], marks: Partial<ProjectDirectory> = {}): ProjectDirectory => ({
	items, total: items.length, complete: true, domains_complete: true,
	domains: [
		{ id: 'domain-a', name: 'Tenant A', enabled: true, kind: 'organization' },
		{ id: 'domain-b', name: 'Tenant B', enabled: true, kind: 'organization' },
		{ id: 'accounts', name: 'Accounts', enabled: true, kind: 'account' },
		{ id: 'personal', name: 'Personal', enabled: true, kind: 'personal' },
	], ...marks,
});
const seeds = [
	project('p-old', { name: 'research', created_at: '2026-01-01T00:00:00Z' }),
	project('p-new', { name: 'research', domain_id: 'domain-b', created_at: '2026-12-01T00:00:00Z' }),
	project('p-undated', { name: 'legacy' }),
];
let answer: ProjectDirectory;
const links = () => [...document.querySelectorAll<HTMLAnchorElement>('tbody a[href^="/admin/projects/"]')].map(link => link.getAttribute('href'));
const reads = () => mocks.get.mock.calls.filter(([path]) => path === LISTING).length;
const loaded = () => waitFor(() => expect(links().length).toBeGreaterThan(0));
const header = () => within(document.querySelector('thead') as HTMLElement);
const search = () => screen.getByRole('searchbox', { name: tc('table.search') }) as HTMLInputElement;
async function keepOnly(column: string, value: string) {
	const name = tc('table.filterColumn', { column });
	await fireEvent.click(header().getByRole('button', { name }));
	const filter = within(await screen.findByRole('dialog', { name }));
	await fireEvent.click(filter.getByRole('button', { name: tc('table.selectNone') }));
	await fireEvent.click(filter.getByRole('checkbox', { name: value }));
	await fireEvent.click(filter.getByRole('button', { name: tc('actions.close') }));
}

beforeEach(() => {
	vi.resetAllMocks(); initLocale('en');
	auth.set({ ...initialAuth }); authReady.set(true); projectSwitching.set(false); logoutInProgress.set(false);
	vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() })));
	const url = new SvelteURL('http://localhost/admin/projects');
	Object.assign(page, { url });
	mocks.goto.mockImplementation(async (next: URL) => { url.search = next.search; });
	answer = directory(seeds);
	mocks.get.mockImplementation(async (path: string) => { if (path === LISTING) return answer; throw new Error(`Unexpected request ${path}`); });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); initLocale('ko'); });

describe('projects of every domain', () => {
	it('opens without a domain choice, newest first, and links each row with its own domain', async () => {
		render(Route); await loaded();
		expect(links()).toEqual(['/admin/projects/p-new?domain_id=domain-b', '/admin/projects/p-old?domain_id=domain-a', '/admin/projects/p-undated?domain_id=domain-a']);
		expect(screen.getByRole('cell', { name: 'Tenant B' })).toBeTruthy();
		expect(screen.queryByText(td('scope.required'))).toBeNull();
		expect(screen.getByText('3 of 3 projects')).toBeTruthy();
		expect(reads()).toBe(1);
	});

	it('filters by domain in the table and shares the filter in the address', async () => {
		render(Route); await loaded();
		await keepOnly('Domain', 'Tenant B');
		expect(links()).toEqual(['/admin/projects/p-new?domain_id=domain-b']);
		expect(screen.getByText('1 of 3 projects')).toBeTruthy();
		await waitFor(() => expect(page.url.searchParams.get('domain_id')).toBe('domain-b'));
		await fireEvent.click(screen.getByRole('button', { name: t('projectPage.reset') }));
		expect(links()).toHaveLength(3);
		await waitFor(() => expect(page.url.searchParams.has('domain_id')).toBe(false));
		expect(reads()).toBe(1);
	});

	it('offers the quota editor of each project with its own domain', async () => {
		render(Route); await loaded();
		const quota = [...document.querySelectorAll<HTMLAnchorElement>('tbody a[href^="/admin/quotas"]')].map(link => link.getAttribute('href'));
		expect(quota).toHaveLength(links().length);
		for (const href of quota) expect(href).toMatch(/^\/admin\/quotas\?domain=[^&]+&project=[^&]+$/);
	});

	it('opens a link that names a domain already filtered', async () => {
		page.url.search = '?domain_id=domain-a';
		render(Route); await loaded();
		expect(links()).toHaveLength(2);
		expect(mocks.goto).not.toHaveBeenCalled();
	});

	it('searches and pages over the whole listing without another request', async () => {
		answer = directory(Array.from({ length: 3000 }, (_, index) => project(`bulk-${index}`, { created_at: new Date(Date.UTC(2026, 0, 1) + index * 60_000).toISOString() })));
		render(Route); await loaded();
		expect(links()).toHaveLength(20);
		expect(links()[0]).toContain('bulk-2999');
		await fireEvent.click(screen.getByRole('button', { name: /Next/ }));
		expect(links()[0]).toContain('bulk-2979');
		await fireEvent.input(search(), { target: { value: '^bulk-7$' } });
		await waitFor(() => expect(links()).toEqual(['/admin/projects/bulk-7?domain_id=domain-a']));
		expect((screen.getByRole('button', { name: /Next/ }) as HTMLButtonElement).disabled).toBe(true);
		expect(reads()).toBe(1);
	}, 30_000);

	it('says when the listing or the domain names are incomplete', async () => {
		answer = directory(seeds, { complete: false, domains_complete: false, domains: [] });
		render(Route); await loaded();
		expect(screen.getByText(t('directory.incomplete'))).toBeTruthy();
		expect(screen.getByText(t('directory.domainsIncomplete'))).toBeTruthy();
	});

	it('shows a failed listing as an error, not as an empty directory', async () => {
		mocks.get.mockRejectedValue(new ApiError(503, 'Identity is unavailable'));
		render(Route);
		expect(await screen.findByText('Identity is unavailable')).toBeTruthy();
		expect(screen.queryByText(t('projectPage.empty'))).toBeNull();
	});
});

describe('changes name the domain of their target', () => {
	it('edits a project under its own domain, not the domain of its namesake', async () => {
		mocks.patch.mockResolvedValue({});
		render(Route); await loaded();
		const row = within(document.querySelector('a[href*="p-new"]')!.closest('tr')!);
		await fireEvent.click(row.getByRole('button', { name: t('actions.edit') }));
		await fireEvent.click(await screen.findByRole('button', { name: t('actions.save') }));
		await waitFor(() => expect(mocks.patch).toHaveBeenCalledOnce());
		expect(mocks.patch.mock.calls[0][0]).toBe('/api/v1/admin/projects/p-new?domain_id=domain-b');
	});

	it('asks the create dialog for the domain and offers only domains that accept projects', async () => {
		const created = project('p-created', { name: 'fresh', domain_id: 'domain-b', created_at: '2026-12-20T00:00:00Z' });
		mocks.post.mockImplementation(async () => { answer = directory([...answer.items, created]); return { id: created.id }; });
		render(Route); await loaded();
		await fireEvent.click(document.querySelector('[data-tour="admin-projects-create-open"]')!);
		await fireEvent.input(document.querySelector('[data-tour="admin-projects-create-form"] input[type="text"]')!, { target: { value: 'fresh' } });
		const submit = document.querySelector('[data-tour="admin-projects-create-submit"]') as HTMLButtonElement;
		expect(submit.disabled).toBe(true);
		await fireEvent.click(document.getElementById('admin-project-create-domain')!);
		expect(screen.getAllByRole('option')).toHaveLength(2);
		await fireEvent.click(screen.getByRole('option', { name: /Tenant B/ }));
		await fireEvent.click(submit);
		await waitFor(() => expect(links()[0]).toBe('/admin/projects/p-created?domain_id=domain-b'));
		expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/api/v1/admin/projects?domain_id=domain-b', expect.objectContaining({ name: 'fresh', domain_id: 'domain-b' }), 'token', 'project');
	});
});

describe('access and ownership', () => {
	it.each([{ isSystemAdmin: false }, { isSystemAdmin: false, isDomainManager: true }])('requests nothing for a caller who is no system administrator (%o)', async state => {
		auth.set({ ...initialAuth, ...state } as never);
		render(Route); await tick();
		expect(screen.getByText(td('scope.denied'))).toBeTruthy();
		expect(mocks.get).not.toHaveBeenCalled();
	});

	it('settles a pending refresh across bearer renewal and keeps the search', async () => {
		render(Route); await loaded();
		const pending = Promise.withResolvers<ProjectDirectory>();
		mocks.get.mockReturnValueOnce(pending.promise);
		const refresh = screen.getByRole('button', { name: tc('autoRefresh.refreshNow') }) as HTMLButtonElement;
		await fireEvent.click(refresh);
		expect(mocks.get.mock.calls.at(-1)![3]).toEqual({ refresh: true });
		await fireEvent.input(search(), { target: { value: '^legacy$' } });
		auth.update(state => ({ ...state, token: 'renewed-token' }));
		pending.resolve(answer); await tick(); await tick();
		await waitFor(() => expect(refresh.disabled).toBe(false));
		expect(search().value).toBe('^legacy$');
		expect(links()).toHaveLength(1);
	});

	it('discards a pending answer when the caller changes, even to an equal identity', async () => {
		const pending = Promise.withResolvers<ProjectDirectory>();
		mocks.get.mockReturnValueOnce(pending.promise).mockResolvedValue(directory([]));
		render(Route);
		await waitFor(() => expect(reads()).toBe(1));
		auth.update(state => ({ ...state, projectId: 'other-project' }));
		auth.update(state => ({ ...state, projectId: 'project' }));
		pending.resolve(directory([project('stale-private')]));
		await waitFor(() => expect(screen.getByText(t('projectPage.empty'))).toBeTruthy());
		expect(links()).toEqual([]);
	});
});
