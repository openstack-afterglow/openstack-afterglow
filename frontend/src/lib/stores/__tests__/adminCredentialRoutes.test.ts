import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { SvelteURL } from 'svelte/reactivity';
import { get } from 'svelte/store';
import ApplicationCredentialsPage from '../../../routes/admin/application-credentials/+page.svelte';
import UserCredentialsPage from '../../../routes/admin/user-credentials/+page.svelte';
import { acceptAuthVerification, auth, authReady, getAuthVerificationEpoch, projectSwitching } from '$lib/stores/auth';
import { t } from '$lib/i18n/ns/admin-identity';
import { t as dt } from '$lib/i18n/ns/domain-admin';

const { request, choice, page, goto } = vi.hoisted(() => ({
  request: vi.fn(), choice: vi.fn(), goto: vi.fn(),
  page: { url: new URL('https://afterglow.test/admin/application-credentials'), state: {} },
}));
vi.mock('$app/state', () => ({ page }));
vi.mock('$app/navigation', () => ({ goto }));
const SWITCH = '/api/v1/admin/self-service-credentials';
vi.mock('$lib/api/adminCredentials', () => ({ credentialRequest: (path: string, ...rest: unknown[]) => (path === SWITCH ? choice : request)(path, ...rest) }));
const initialAuth = get(auth);
const DAY = 86_400_000;

/** Two domains hold a user of the same name; one owner is gone. */
function row(id: string, user: string, domain: string, extra: Record<string, unknown> = {}) {
  return {
    id, domain_id: domain, user_id: `${user}-${domain}`, user_name: user, user_domain_id: domain, user_domain_name: `Domain ${domain.toUpperCase()}`, user_state: 'ok',
    project_id: `project-${domain}`, project_name: 'demo', project_domain_id: 'shared', project_domain_name: 'Shared', project_state: 'ok', ...extra,
  };
}
const app = (id: string, user: string, domain: string, expires: number | null = null, extra = {}) => row(id, user, domain, {
  name: `name-${id}`, description: '', unrestricted: false, roles: [], expires_at: expires === null ? null : new Date(Date.now() + expires * DAY).toISOString(), ...extra,
});
const key = (id: string, user: string, domain: string, type: string) => row(id, user, domain, { type });
const answer = (items: unknown[], extra = {}) => ({ items, managed: {}, failures: [], next: null, ...extra });
const names = () => within(screen.getByRole('table')).getAllByRole('row').slice(1).map(line => within(line).getAllByRole('cell')[0].textContent);

function open(component: typeof ApplicationCredentialsPage, path: string) {
  page.url = new SvelteURL(path, 'https://afterglow.test'); render(component);
}
beforeEach(() => {
  request.mockReset().mockResolvedValue(answer([]));
  choice.mockReset().mockResolvedValue({ applications: true, access_keys: false });
  goto.mockReset().mockImplementation(async (url: URL) => { page.url.search = url.search; });
  auth.set({ ...initialAuth, token: 'token', userId: 'caller', username: 'Caller', projectId: 'project-a', projectName: 'Project A', domainId: 'a', domainName: 'Domain A', isSystemAdmin: true });
  expect(acceptAuthVerification(getAuthVerificationEpoch(), {})).toBe(true); projectSwitching.set(false);
});
afterEach(() => { cleanup(); auth.set(initialAuth); authReady.set(false); projectSwitching.set(false); });

describe.each([
  { component: ApplicationCredentialsPage, path: '/admin/application-credentials' },
  { component: UserCredentialsPage, path: '/admin/user-credentials' },
])('the list on $path', ({ component, path }) => {
  it('opens with everything and has no domain or user picker above the table', async () => {
    open(component, path);
    await vi.waitFor(() => expect(screen.getAllByText(t('credentials.empty')).length).toBeGreaterThan(0));
    expect(request.mock.calls.map(([url]) => url)).toEqual([`/api/v1${path}/all`]);
    expect(screen.queryByRole('combobox')).toBeNull();
  });
  it('does not say that nothing exists while it loads, after a failure, or when a part is missing', async () => {
    const pending = Promise.withResolvers<unknown>(); request.mockReturnValueOnce(pending.promise);
    open(component, path);
    await vi.waitFor(() => expect(request).toHaveBeenCalled()); expect(screen.queryByText(t('credentials.empty'))).toBeNull();
    pending.resolve(answer([], { failures: [{ kind: 'domain', id: 'b', name: 'Domain B', reason: 'unavailable' }] }));
    await vi.waitFor(() => expect(screen.getByText(t('credentials.partDomain', { name: 'Domain B' }))).toBeTruthy());
    expect(screen.queryByText(t('credentials.empty'))).toBeNull(); expect(screen.getAllByText(t('credentials.notConfirmed')).length).toBeGreaterThan(0);
    request.mockRejectedValueOnce(new Error('offline')); await fireEvent.click(screen.getByRole('button', { name: t('credentials.refresh') }));
    await vi.waitFor(() => expect(screen.getByText(new RegExp(t('credentials.unavailable')))).toBeTruthy());
    expect(screen.queryByText(t('credentials.empty'))).toBeNull();
  });
  it('refuses a user who is not a system administrator without asking the server', async () => {
    auth.update(state => ({ ...state, isSystemAdmin: false })); open(component, path);
    await vi.waitFor(() => expect(screen.getByText(dt('scope.denied'))).toBeTruthy());
    expect(request).not.toHaveBeenCalled(); expect(screen.queryByRole('table')).toBeNull();
  });
  it('counts system-managed records without showing them', async () => {
    request.mockResolvedValue(answer([], { managed: { totp: 2, 'system-account': 1 } })); open(component, path);
    await vi.waitFor(() => expect(screen.getByText(new RegExp(`totp 2, ${t('credentials.systemAccount')} 1`))).toBeTruthy());
  });
});

describe('filters over the whole list', () => {
  const rows = [app('one', 'alex', 'a', 5), app('two', 'alex', 'b', -1), app('three', 'kim', 'b'), app('gone', '', 'c', 90, { user_id: 'lost-user', user_domain_id: null, user_domain_name: '', user_state: 'deleted' })];
  it('opens an older link as a filter and removes it from the address with the filter', async () => {
    request.mockResolvedValue(answer(rows)); open(ApplicationCredentialsPage, '/admin/application-credentials?domain_id=b');
    await vi.waitFor(() => expect(names()).toEqual(['name-two', 'name-three']));
    page.url.searchParams.set('user_id', 'alex-b');
    await vi.waitFor(() => expect(names()).toEqual(['name-two']));
    page.url.search = '';
    await vi.waitFor(() => expect(names()).toHaveLength(4));
  });
  it('separates equal user names of two domains and names both domains', async () => {
    request.mockResolvedValue(answer(rows)); open(ApplicationCredentialsPage, '/admin/application-credentials');
    await vi.waitFor(() => expect(names()).toHaveLength(4));
    for (const label of ['userName', 'userDomain', 'projectName', 'projectDomain'] as const) expect(screen.getAllByText(t(`credentials.${label}`)).length).toBeGreaterThan(0);
    await fireEvent.click(within(screen.getAllByRole('columnheader')[1]).getAllByRole('button').at(-1)!);
    await vi.waitFor(() => expect(screen.getByText('alex · Domain A')).toBeTruthy()); expect(screen.getByText('alex · Domain B')).toBeTruthy();
  });
  it('shows a deleted owner by ID, and expiry states', async () => {
    request.mockResolvedValue(answer(rows)); open(ApplicationCredentialsPage, '/admin/application-credentials');
    await vi.waitFor(() => expect(names()).toHaveLength(4)); const table = within(screen.getByRole('table'));
    expect(table.getByText('lost-user')).toBeTruthy(); expect(table.getByText(t('credentials.ownerDeleted'))).toBeTruthy();
    expect(table.getByText(t('credentials.expiringSoon'))).toBeTruthy(); expect(table.getByText(dt('credentials.expired'))).toBeTruthy(); expect(table.getByText(dt('credentials.neverExpires'))).toBeTruthy();
  });
  it('names the S3 keys that people issued on the web', async () => {
    request.mockResolvedValue(answer([{ ...key('k1', 'kim', 'a', 'ec2'), key_name: 'backup' }, { ...key('k2', 'kim', 'b', 'ec2'), key_name: '' }]));
    open(UserCredentialsPage, '/admin/user-credentials');
    await vi.waitFor(() => expect(names()).toEqual(['ec2 · backup', 'ec2']));
  });
  it('searches rows beyond the first page', async () => {
    request.mockResolvedValue(answer(Array.from({ length: 3000 }, (_, index) => key(`k${index}`, `user${index}`, 'a', index === 2999 ? 'rare' : 'ec2'))));
    open(UserCredentialsPage, '/admin/user-credentials'); await vi.waitFor(() => expect(names()).toHaveLength(20));
    await fireEvent.input(screen.getAllByRole('searchbox')[0] ?? screen.getAllByRole('textbox')[0], { target: { value: 'user2999' } });
    await vi.waitFor(() => expect(names()).toEqual(['rare']));
  });
});

describe('the self-service switch', () => {
  const box = (label: string) => screen.getByRole('checkbox', { name: label }) as HTMLInputElement;
  it('shows the stored choice of its own kind and changes only that', async () => {
    open(ApplicationCredentialsPage, '/admin/application-credentials');
    const label = t('credentials.selfService.application');
    await vi.waitFor(() => expect(box(label).disabled).toBe(false)); expect(box(label).checked).toBe(true);
    choice.mockResolvedValue({ applications: false, access_keys: false });
    await fireEvent.click(box(label));
    await vi.waitFor(() => expect(box(label).disabled).toBe(false)); expect(box(label).checked).toBe(false);
    expect(choice.mock.calls.map(([, , method, body]) => [method, body])).toEqual([['GET', undefined], ['PUT', { applications: false }]]);
    cleanup(); open(UserCredentialsPage, '/admin/user-credentials');
    await vi.waitFor(() => expect(box(t('credentials.selfService.user')).disabled).toBe(false));
  });
  it('shows no position as real when the choice cannot be read or saved', async () => {
    choice.mockRejectedValueOnce(new Error('offline')); open(UserCredentialsPage, '/admin/user-credentials');
    await vi.waitFor(() => expect(screen.getByText(new RegExp(t('credentials.selfService.failed').slice(0, 12)))).toBeTruthy());
    expect(box(t('credentials.selfService.user')).disabled).toBe(true);
  });
});
