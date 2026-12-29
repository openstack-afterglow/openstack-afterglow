import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { activeFilters, filterRows } from '$lib/components/ui/__tests__/filterRows';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { tick } from 'svelte';
import { writable } from 'svelte/store';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), delete: vi.fn(), listDomains: vi.fn() }));
vi.mock('$app/state', () => ({ page: { url: new URL('http://localhost/admin/groups') } }));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: mocks, ApiError: class ApiError extends Error {} }));
vi.mock('$lib/api/domains', () => ({ domainsApi: { list: mocks.listDomains } }));
vi.mock('$lib/stores/auth', () => ({
  auth: writable({ token: 'token', sessionId: 'login-a', userId: 'actor', identityDomainId: 'accounts', domainId: 'working', projectId: 'project-a', isSystemAdmin: true, roles: ['admin'] }),
  authReady: writable(true), projectSwitching: writable(false),
}));
vi.mock('$lib/utils/autoRefresh.svelte', () => ({ createAutoRefresh: () => ({ active: false, intervalSeconds: 60, intervalOptions: [30, 60] }) }));

import { auth, authReady, projectSwitching } from '$lib/stores/auth';
import { t as commonT } from '$lib/i18n/ns/common';
import { t as domainT } from '$lib/i18n/ns/domain-admin';
import { t as identityT } from '$lib/i18n/ns/admin-identity';
import Route from '../../../../../routes/admin/groups/+page.svelte';

const domain = { id: 'domain-a', name: 'Domain A', description: '', enabled: true };
const anotherDomain = { ...domain, id: 'domain-b', name: 'Domain B' };
const group = { id: 'group-a', name: 'Domain A group', description: '', domain_id: domain.id, created_at: null };
const anotherGroup = { ...group, id: 'group-b', name: 'Domain B group', domain_id: anotherDomain.id };
const user = { id: 'native-user-a', name: 'New member', email: 'member@example.test', domain_id: domain.id, enabled: true };
const directory = (items = [group, anotherGroup]) => ({ items, total: items.length, complete: true, domains: [domain, anotherDomain], domains_complete: true });
const path = '/api/v1/admin/groups/directory';
const refresh = () => fireEvent.click(screen.getByRole('button', { name: commonT('autoRefresh.refreshNow') }));

beforeEach(() => {
  vi.resetAllMocks();
  auth.update((state) => ({ ...state, token: 'token', sessionId: 'login-a', userId: 'actor', identityDomainId: 'accounts', domainId: 'working', projectId: 'project-a', isSystemAdmin: true, roles: ['admin'] }));
  authReady.set(true); projectSwitching.set(false);
  mocks.listDomains.mockResolvedValue({ items: [domain, anotherDomain] });
  mocks.get.mockImplementation((request: string) => {
    if (request === path) return Promise.resolve(directory());
    if (request === '/api/v1/admin/groups/group-a/users?domain_id=domain-a') return Promise.resolve([]);
    if (request === '/api/v1/admin/domains/domain-a/members') return Promise.resolve({ domain_id: domain.id, items: [user] });
    throw new Error(`Unexpected fixture request: ${request}`);
  });
});
afterEach(cleanup);

it('loads groups across domains and retains the same-administrator filters and open members through refresh', async () => {
  render(Route);
  await screen.findByText(anotherGroup.name);
  const column = identityT('form.name');
  await filterRows('^Domain A group$', { column });
  expect(screen.queryByText(anotherGroup.name)).toBeNull();
  await fireEvent.click(screen.getAllByRole('button', { name: identityT('groupCard.members') })[0]);
  await screen.findByText(user.email);
  const candidates = screen.getByRole('searchbox', { name: identityT('groupCard.userSearch') });
  await fireEvent.input(candidates, { target: { value: '^New member$' } });
  auth.update((state) => ({ ...state, token: 'renewed' }));
  await tick();
  await refresh();
  await waitFor(() => expect(mocks.get).toHaveBeenCalledWith(path, 'renewed', 'project-a', expect.anything()));
  expect(activeFilters()).toContain(column);
  expect(screen.getByRole('searchbox', { name: identityT('groupCard.userSearch') })).toBe(candidates);
  expect(candidates).toHaveProperty('value', '^New member$');
});

it('does not mount or read the cross-domain directory without system administrator access', async () => {
  auth.update((state) => ({ ...state, isSystemAdmin: false }));
  render(Route);
  await screen.findByText(domainT('scope.denied'));
  expect(mocks.get).not.toHaveBeenCalled();
});

it('discards a pending directory result after revocation and reauthorisation', async () => {
  const pending = Promise.withResolvers<ReturnType<typeof directory>>();
  mocks.get.mockImplementationOnce(() => pending.promise);
  render(Route);
  await waitFor(() => expect(mocks.get).toHaveBeenCalled());
  auth.update((state) => ({ ...state, isSystemAdmin: false }));
  await screen.findByText(domainT('scope.denied'));
  mocks.get.mockResolvedValueOnce(directory([anotherGroup]));
  auth.update((state) => ({ ...state, isSystemAdmin: true }));
  await screen.findByText(anotherGroup.name);
  pending.resolve(directory([group]));
  await tick();
  expect(screen.queryByText(group.name)).toBeNull();
});
