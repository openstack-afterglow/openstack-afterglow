import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { get } from 'svelte/store';
import { createAdminCredentialsController } from '../adminCredentialsController.svelte';
import { auth } from '$lib/stores/auth';
import { ApiError } from '$lib/api/errors';
import type { ApplicationCredential, CredentialAuthority, UserCredential } from '$lib/types/adminCredential';
import { t } from '$lib/i18n/ns/admin-identity';
import { t as dt } from '$lib/i18n/ns/domain-admin';

const { request } = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock('$lib/api/adminCredentials', () => ({ credentialRequest: request }));
const initialAuth = get(auth);
const actor: CredentialAuthority = { sessionId: 's', token: 'bearer-a', userId: 'user-a', projectId: 'project-a', admin: true, ready: true };
const APPS = '/api/v1/admin/application-credentials/all';
const USERS = '/api/v1/admin/user-credentials/all';
const owner = {
  user_id: 'user-a', user_name: 'Actor', user_domain_id: 'domain-a', user_domain_name: 'Domain A', user_state: 'ok' as const,
  project_id: 'project-a', project_name: 'Project A', project_domain_id: 'domain-b', project_domain_name: 'Domain B', project_state: 'ok' as const,
};
const app: ApplicationCredential = { ...owner, id: 'app-a', domain_id: 'domain-a', name: 'robot', description: '', expires_at: null, roles: [{ id: 'reader-id', name: 'reader' }], unrestricted: false };
const key: UserCredential = { ...owner, id: 'cred-a', domain_id: 'domain-a', type: 'cert' };
const context = { domain_id: 'domain-a', user_id: 'user-a', project_id: 'project-a', project_domain_id: 'domain-b', roles: app.roles };
const owners = { users: [{ id: 'user-a', name: 'Actor', domain_id: 'domain-a', domain_name: 'Domain A' }], projects: [{ id: 'project-a', name: 'Project A', domain_id: 'domain-b', domain_name: 'Domain B' }], failures: [] };
const list = (items: unknown[], extra = {}) => ({ items, managed: {}, failures: [], next: null, ...extra });
const OWNER_QUERY = 'user_id=user-a&user_domain_id=domain-a&project_id=project-a&project_domain_id=domain-b';

type Call = [path: string, authority: CredentialAuthority, method?: string, body?: Record<string, unknown>];
const calls = () => request.mock.calls as unknown as Call[];
const sent = (method: string) => calls().filter(call => call[2] === method);
function respond(path: string, _actor: CredentialAuthority, method = 'GET', body?: Record<string, unknown>) {
  if (path.endsWith('/context')) return Promise.resolve(context);
  if (path.endsWith('/owners')) return Promise.resolve(owners);
  if (method === 'POST') return Promise.resolve(path === APPS ? { ...app, id: 'app-new', secret: 'issued-once' } : { ...key, id: 'cred-new', type: body?.type });
  if (method === 'PATCH') return Promise.resolve({ ...key, type: body?.type });
  if (method === 'DELETE') return Promise.resolve(undefined);
  if (path.includes('/cred-a?')) return Promise.resolve({ ...key, ...(path.includes('sensitive=true') ? { blob: 'old-blob' } : {}) });
  if (path.includes('/app-a?')) return Promise.resolve(app);
  return Promise.resolve(list(path.startsWith(APPS) ? [app] : [key]));
}
const settled = (ctrl: ReturnType<typeof createAdminCredentialsController>) => vi.waitFor(() => expect(ctrl.loading).toBe(false));
async function ready(kind: 'application' | 'user' = 'application') {
  const ctrl = createAdminCredentialsController(kind);
  ctrl.setAuthority(actor); await settled(ctrl);
  return ctrl;
}
async function draftApplication() {
  const ctrl = await ready(); await ctrl.open('create');
  ctrl.draft.name = 'robot'; ctrl.draft.role_ids = ['reader-id'];
  return ctrl;
}
async function draftUser() {
  const ctrl = await ready('user'); await ctrl.open('create');
  Object.assign(ctrl.draft, { user_id: 'user-a', project_id: 'project-a', type: 'cert', blob: 'new-blob' });
  return ctrl;
}
beforeEach(() => { request.mockReset().mockImplementation(respond); });
afterEach(() => { auth.set(initialAuth); });

describe('the cross-domain list', () => {
  it('reads everything at once without a domain or a user', async () => {
    const apps = await ready(), users = await ready('user');
    expect(calls().map(([path]) => path)).toEqual([APPS, USERS]);
    expect(apps.items).toEqual([app]); expect(users.items).toEqual([key]);
    expect(apps.complete && users.complete).toBe(true);
    apps.dispose(); users.dispose();
  });
  it('follows every batch of several thousand users, shows progress, and is complete only at the end', async () => {
    const gates = Array.from({ length: 3 }, () => Promise.withResolvers<void>());
    request.mockImplementation(async (path: string) => {
      const after = new URL(path, 'https://afterglow.test').searchParams.get('after');
      const index = after ? Number(after.slice(1)) + 1 : 0;
      await gates[index].promise;
      return list([{ ...app, id: `app-${index}` }], { managed: { 'system-account': 1 }, scanned: Math.min((index + 1) * 1200, 3000), total: 3000, next: index < 2 ? `u${index}` : null });
    });
    const ctrl = createAdminCredentialsController('application'); ctrl.setAuthority(actor);
    expect(ctrl.loading).toBe(true); expect(ctrl.complete).toBe(false);
    gates[0].resolve(); await vi.waitFor(() => expect(ctrl.progress).toEqual({ scanned: 1200, total: 3000 }));
    expect(ctrl.items).toHaveLength(1); expect(ctrl.complete).toBe(false);
    gates[1].resolve(); gates[2].resolve(); await settled(ctrl);
    expect(ctrl.items.map(row => row.id)).toEqual(['app-0', 'app-1', 'app-2']);
    expect(ctrl.managed).toEqual({ 'system-account': 3 }); expect(ctrl.complete).toBe(true); ctrl.dispose();
  });
  it('never calls a list with missing parts or a failed list complete', async () => {
    const failure = { kind: 'user', id: 'user-b', name: 'Other', reason: 'unavailable' };
    request.mockResolvedValueOnce(list([], { failures: [failure] }));
    const ctrl = await ready();
    expect(ctrl.failures).toEqual([failure]); expect(ctrl.complete).toBe(false);
    request.mockRejectedValueOnce(new ApiError(503, '', 'credential_unavailable')); await ctrl.load();
    expect(ctrl.error).toBe(t('credentials.unavailable')); expect(ctrl.complete).toBe(false); ctrl.dispose();
  });
  it('keeps the rows it has when a later batch or a reload fails', async () => {
    request.mockResolvedValueOnce(list([app], { next: 'u1', scanned: 1, total: 2 })).mockRejectedValueOnce(new ApiError(503, '', ''));
    const ctrl = await ready();
    expect(ctrl.items).toEqual([app]); expect(ctrl.error).not.toBe(''); expect(ctrl.complete).toBe(false);
    await ctrl.load(); expect(ctrl.complete).toBe(true);
    request.mockRejectedValueOnce(new ApiError(503, '', '')); await ctrl.load();
    expect(ctrl.items).toEqual([app]); expect(ctrl.complete).toBe(false); ctrl.dispose();
  });
  it('stops instead of looping when the cursor does not move', async () => {
    request.mockResolvedValue(list([app], { next: 'same', scanned: 1, total: 2 }));
    const ctrl = await ready();
    expect(request).toHaveBeenCalledTimes(2); expect(ctrl.error).not.toBe(''); ctrl.dispose();
  });
  it('asks the server to skip its cache on a manual refresh, for every batch', async () => {
    const ctrl = await ready(); request.mockClear();
    request.mockResolvedValueOnce(list([app], { next: 'u1' })); await ctrl.load();
    expect(calls().map(([path]) => path)).toEqual([`${APPS}?refresh=true`, `${APPS}?after=u1&refresh=true`]); ctrl.dispose();
  });
  it('does nothing for a caller who is not a system administrator', async () => {
    const ctrl = createAdminCredentialsController('user'); ctrl.setAuthority({ ...actor, admin: false });
    await ctrl.load(); await ctrl.open('create'); await ctrl.open('delete', key);
    expect(request).not.toHaveBeenCalled(); expect(ctrl.allowed).toBe(false); expect(ctrl.mode).toBeNull(); ctrl.dispose();
  });
  it('blocks a bearer that the server says is no administrator, and only that bearer', async () => {
    const ctrl = await draftApplication(); await ctrl.submit();
    request.mockRejectedValueOnce(new ApiError(403, '', 'credential_admin_denied')); await ctrl.load();
    expect(ctrl.allowed).toBe(false); expect(ctrl.issued).toBeNull(); expect(ctrl.items).toEqual([]);
    ctrl.setAuthority(actor); expect(ctrl.allowed).toBe(false);
    ctrl.setAuthority({ ...actor, token: 'bearer-b' }); expect(ctrl.allowed).toBe(true); ctrl.dispose();
  });
  it('ignores a late answer or denial that belongs to an older identity', async () => {
    const ctrl = await ready(); const pending = Promise.withResolvers<unknown>(); request.mockReturnValueOnce(pending.promise);
    const loading = ctrl.load(); ctrl.setAuthority({ ...actor, projectId: 'project-b', token: 'bearer-b' });
    pending.reject(new ApiError(403, '', 'credential_admin_denied')); await loading; await settled(ctrl);
    expect(ctrl.allowed).toBe(true); expect(ctrl.error).toBe(''); ctrl.dispose();
  });
});

describe('exact owners', () => {
  it('names the whole owner of the row for reading, editing and deleting', async () => {
    const apps = await ready(); await apps.open('detail', app); await apps.open('delete', app);
    expect(sent('DELETE')).toHaveLength(0); await apps.submit(); apps.dispose();
    expect(sent('DELETE')[0][0]).toBe(`${APPS}/app-a?${OWNER_QUERY}`);
    const users = await ready('user'); await users.open('detail', key); await users.reveal(true);
    expect(users.owners).toEqual(owners); expect(users.draft.blob).toBe('old-blob');
    users.draft.blob = 'changed'; await users.submit();
    expect(sent('PATCH')[0][0]).toBe(`${USERS}/cred-a?${OWNER_QUERY}`); expect(sent('PATCH')[0][3]?.blob).toBe('changed');
    expect(users.draft.blob).toBe(''); users.dispose();
  });
  it('leaves the domain of a deleted owner out, and does not touch an owner that was not verified', async () => {
    const gone = { ...app, user_domain_id: null, user_name: '', user_state: 'deleted' as const };
    const ctrl = await ready(); await ctrl.open('delete', gone); await ctrl.submit();
    expect(sent('DELETE')[0][0]).toBe(`${APPS}/app-a?user_id=user-a&project_id=project-a&project_domain_id=domain-b`);
    const unknown = { ...app, user_domain_id: null, user_state: 'unknown' as const };
    expect(ctrl.canManageCredential(unknown)).toBe(false); await ctrl.open('delete', unknown);
    expect(ctrl.mode).toBeNull(); expect(sent('DELETE')).toHaveLength(1); ctrl.dispose();
  });
  it.each([{ user_id: 'user-b' }, { project_id: 'project-b' }, { id: 'other' }])('refuses details that describe another row: %o', async changed => {
    const ctrl = await ready('user'); await ctrl.open('detail', key);
    request.mockResolvedValueOnce({ ...key, ...changed, blob: 'foreign-blob' }); await ctrl.reveal();
    expect(ctrl.modalError).toBe(t('credentials.scopeDenied')); expect(JSON.stringify(ctrl.detail)).not.toContain('foreign-blob'); ctrl.dispose();
  });
  it('explains that a system-managed type cannot be created', async () => {
    const ctrl = await draftUser(); request.mockRejectedValueOnce(new ApiError(403, '', 'credential_managed')); await ctrl.submit();
    expect(ctrl.modalError).toBe(t('credentials.managedDenied')); expect(ctrl.mode).toBe('create'); ctrl.dispose();
  });
});

describe('creation and one-time values', () => {
  it('adds the created row with its names and never keeps the one-time value in the list', async () => {
    const ctrl = await draftApplication(); await ctrl.submit();
    expect(ctrl.issued?.secret).toBe('issued-once'); expect(ctrl.items.map(row => row.id)).toEqual(['app-new', 'app-a']);
    expect(JSON.stringify(ctrl.items)).not.toContain('issued-once');
    ctrl.close(); expect(ctrl.issued).toBeNull(); ctrl.dispose();
  });
  it.each(['sessionId', 'token', 'userId', 'projectId', 'admin', 'ready'] as const)('drops it at once when %s changes', async field => {
    const ctrl = await draftApplication(); await ctrl.submit(); expect(ctrl.issued).not.toBeNull();
    ctrl.setAuthority({ ...actor, [field]: field === 'admin' || field === 'ready' ? false : 'changed' });
    expect(ctrl.issued).toBeNull(); expect(ctrl.mode).toBeNull(); ctrl.dispose();
  });
  it('keeps settled rows when only the bearer of the same owner is renewed', async () => {
    const ctrl = await ready('user'); await ctrl.open('detail', key); request.mockClear();
    ctrl.setAuthority({ ...actor, token: 'bearer-b' });
    expect(ctrl.mode).toBeNull(); expect(ctrl.items).toEqual([key]); expect(request).not.toHaveBeenCalled(); ctrl.dispose();
  });
  it.each(['close', 'dispose', 'authority'] as const)('does not publish a late creation after %s', async event => {
    const ctrl = await draftApplication(); const pending = Promise.withResolvers<unknown>(); request.mockReturnValueOnce(pending.promise);
    const saving = ctrl.submit();
    if (event === 'authority') { ctrl.setAuthority({ ...actor, projectId: 'project-b' }); ctrl.setAuthority(actor); } else ctrl[event]();
    pending.resolve({ ...app, secret: 'late' }); await saving;
    expect(ctrl.issued).toBeNull(); expect(ctrl.mode).toBeNull(); ctrl.dispose();
  });
  it.each([{ project_id: 'foreign' }, { user_id: 'foreign' }])('refuses a creation context or result of another owner: %o', async foreign => {
    const ctrl = await ready(); request.mockResolvedValueOnce({ ...context, ...foreign }); await ctrl.open('create');
    expect(ctrl.context).toBeNull(); expect(ctrl.modalError).toBe(t('credentials.scopeDenied'));
    ctrl.draft.role_ids = ['reader-id']; await ctrl.submit(); expect(sent('POST')).toHaveLength(0); ctrl.dispose();
    const second = await draftApplication(); request.mockResolvedValueOnce({ ...app, ...foreign, secret: 'foreign-value' }); await second.submit();
    expect(second.issued).toBeNull(); expect(second.modalError).toBe(t('credentials.scopeDenied')); second.dispose();
  });
  it('offers no retired roles and sends only roles of this sign-in', async () => {
    const ctrl = await ready();
    request.mockResolvedValueOnce({ ...context, roles: [{ id: 'old', name: 'lumen_admin', assignable: true }, { id: 'flagged', name: 'operator_old', retired: true }, { id: 'native-admin', name: 'admin', assignable: false }] });
    await ctrl.open('create'); expect(ctrl.context?.roles.map(role => role.id)).toEqual(['native-admin']);
    ctrl.draft.name = 'robot'; ctrl.draft.role_ids = ['old']; await ctrl.submit(); expect(sent('POST')).toHaveLength(0);
    ctrl.draft.role_ids = ['native-admin']; await ctrl.submit(); expect(sent('POST')[0][3]?.role_ids).toEqual(['native-admin']); ctrl.dispose();
  });
  it('requires a user before registering a user credential', async () => {
    const ctrl = await draftUser(); ctrl.draft.user_id = ''; await ctrl.submit();
    expect(ctrl.modalError).toBe(t('credentials.chooseOwner')); expect(sent('POST')).toHaveLength(0); ctrl.dispose();
  });
  it.each(['application', 'user'] as const)('reports a failed rollback for %s and reads the list again without a second POST', async kind => {
    const ctrl = kind === 'application' ? await draftApplication() : await draftUser(); request.mockClear();
    request.mockRejectedValueOnce(new ApiError(502, '', 'credential_rollback_failed')); await ctrl.submit(); await settled(ctrl);
    expect(ctrl.modalError).toBe(dt('credentials.rollbackFailed')); expect(ctrl.mode).toBe('create');
    expect(sent('POST')).toHaveLength(1); expect(calls()).toHaveLength(2); ctrl.dispose();
  });
  it('drops a late reveal and never offers an application edit', async () => {
    const ctrl = await ready('user'); await ctrl.open('detail', key); const pending = Promise.withResolvers<unknown>(); request.mockReturnValueOnce(pending.promise);
    const revealing = ctrl.reveal(true); ctrl.close(); pending.resolve({ ...key, blob: 'late-blob' }); await revealing;
    expect(ctrl.detail).toBeNull(); expect(ctrl.draft.blob).toBe(''); ctrl.dispose();
    const apps = await ready(); await apps.open('detail', app); await apps.reveal(true); expect(apps.mode).toBe('detail'); apps.dispose();
  });
});
