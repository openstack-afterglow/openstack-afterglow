import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { writable } from 'svelte/store';
import { tick } from 'svelte';
import type * as DomainsModule from '$lib/api/domains';

const mocks = vi.hoisted(() => ({ get: vi.fn(), list: vi.fn() }));
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'token', projectId: 'caller-project', userId: 'admin', isSystemAdmin: true, domainId: 'working', sessionId: 'session' }),
	authReady: writable(true), projectSwitching: writable(false), logoutInProgress: writable(false),
	isAdmin: writable(true), isMockAuthActive: () => false,
}));
vi.mock('$lib/api/client', () => ({ api: { get: mocks.get, prefetch: vi.fn() }, fetchWithAuth: vi.fn(), ApiError: class extends Error {} }));
vi.mock('$lib/api/domains', async importOriginal => ({ ...(await importOriginal<typeof DomainsModule>()), domainsApi: { list: mocks.list } }));
vi.mock('$lib/utils/autoRefresh.svelte', () => ({ createAutoRefresh: () => ({ active: false, intervalSeconds: 60, intervalOptions: [30, 60] }) }));

import ProjectDetail from '../../../../routes/admin/projects/[id]/+page.svelte';
import Groups from '../../../../routes/admin/groups/+page.svelte';
import Applications from '../../../../routes/admin/application-credentials/+page.svelte';
import Credentials from '../../../../routes/admin/user-credentials/+page.svelte';
import { page } from '$app/state';
import { auth, authReady, projectSwitching } from '$lib/stores/auth';
import { t } from '$lib/i18n/ns/domain-admin';

const domain = { id: 'selected-domain', name: 'Selected domain', enabled: true };
const group = { id: 'group-a', name: 'Scoped group', description: '', domain_id: domain.id, created_at: null };
beforeEach(() => {
	mocks.get.mockReset().mockResolvedValue([group]);
	mocks.list.mockReset().mockResolvedValue({ items: [domain] });
	auth.set({ token: 'token', projectId: 'caller-project', userId: 'admin', isSystemAdmin: true, domainId: 'working', sessionId: 'session' } as never);
	authReady.set(true); projectSwitching.set(false);
	Object.assign(page, { url: new URL('http://localhost/admin/groups') });
});
afterEach(cleanup);

describe('required IAM domain boundaries', () => {
	it.each([
		['project detail', ProjectDetail], ['groups', Groups],
		['application credentials', Applications], ['user credentials', Credentials],
	] as const)('does not mount %s inventory under an implicit all-domain scope', async (_name, component) => {
		render(component);
		await screen.findByText(t('scope.required'));
		expect(mocks.get).not.toHaveBeenCalled();
	});
	it('does not publish a domain-scoped group page until the current authority directory is verified', async () => {
		const directory = Promise.withResolvers<unknown>(); mocks.list.mockReturnValueOnce(directory.promise);
		Object.assign(page, { url: new URL(`http://localhost/admin/groups?domain_id=${domain.id}`) });
		render(Groups);
		expect(mocks.get).not.toHaveBeenCalled();
		directory.resolve({ items: [domain] });
		await screen.findByText('Scoped group');
		for (const [path, token, project] of mocks.get.mock.calls) {
			expect(new URL(path, 'http://localhost').searchParams.get('domain_id')).toBe(domain.id);
			expect([token, project]).toEqual(['token', 'caller-project']);
		}
	});
	it('rejects a foreign group listing without exposing its actions', async () => {
		Object.assign(page, { url: new URL(`http://localhost/admin/groups?domain_id=${domain.id}`) });
		mocks.get.mockResolvedValue([{ ...group, domain_id: 'foreign' }]);
		render(Groups);
		await screen.findByRole('alert');
		expect(screen.queryByText('Scoped group')).toBeNull();
	});
	it('rechecks the selected domain before remounting group data for a changed caller project', async () => {
		Object.assign(page, { url: new URL(`http://localhost/admin/groups?domain_id=${domain.id}`) });
		render(Groups); await screen.findByText('Scoped group');
		const directory = Promise.withResolvers<unknown>(); mocks.list.mockReturnValueOnce(directory.promise);
		auth.update(state => ({ ...state, projectId: 'new-project' })); await tick();
		expect(screen.queryByText('Scoped group')).toBeNull();
		const count = mocks.get.mock.calls.length;
		directory.resolve({ items: [domain] }); await screen.findByText('Scoped group');
		expect(mocks.get.mock.calls.slice(count).every(([, , project]) => project === 'new-project')).toBe(true);
	});
	it('preserves a denied domain lookup instead of mounting an empty successful group inventory', async () => {
		Object.assign(page, { url: new URL(`http://localhost/admin/groups?domain_id=${domain.id}`) });
		mocks.list.mockRejectedValue(new Error('denied'));
		render(Groups); await screen.findByText(t('scope.loadFailed'));
		expect(mocks.get).not.toHaveBeenCalled();
	});
	it('unmounts group data while authority is switching or revoked', async () => {
		Object.assign(page, { url: new URL(`http://localhost/admin/groups?domain_id=${domain.id}`) });
		render(Groups); await screen.findByText('Scoped group');
		projectSwitching.set(true); await tick();
		expect(screen.queryByText('Scoped group')).toBeNull();
		auth.update(state => ({ ...state, isSystemAdmin: false })); projectSwitching.set(false);
		await waitFor(() => expect(screen.queryByText('Scoped group')).toBeNull());
	});
	it('never mounts an IAM child with initial metadata after same-tick authority ABA while the directory is pending', async () => {
		const initial = Promise.withResolvers<unknown>();
		const fresh = Promise.withResolvers<unknown>();
		mocks.list.mockReturnValueOnce(initial.promise).mockReturnValueOnce(fresh.promise);
		Object.assign(page, { url: new URL(`http://localhost/admin/groups?domain_id=${domain.id}`) });
		render(Groups);
		await waitFor(() => expect(mocks.list).toHaveBeenCalledTimes(1));
		auth.update(state => ({ ...state, projectId: 'temporary-project' }));
		auth.update(state => ({ ...state, projectId: 'caller-project' }));
		await waitFor(() => expect(mocks.list).toHaveBeenCalledTimes(2));
		initial.resolve({ items: [{ ...domain, name: 'Obsolete metadata' }] });
		await tick(); await tick();
		expect(mocks.get).not.toHaveBeenCalled();
		expect(screen.queryByText('Scoped group')).toBeNull();
		fresh.resolve({ items: [{ ...domain, name: 'Fresh metadata' }] });
		await screen.findByText('Scoped group');
		await fireEvent.click(screen.getByRole('button', { name: t('scope.domain') }));
		expect(screen.queryByRole('option', { name: /Obsolete metadata/ })).toBeNull();
		expect(screen.getByRole('option', { name: /Fresh metadata/ })).toBeTruthy();
	});
});
