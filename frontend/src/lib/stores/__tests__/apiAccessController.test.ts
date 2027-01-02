import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createApiAccessController } from '../apiAccessController.svelte';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/account';
import type { ApiAccessOptions } from '$lib/types/apiAccess';

const { send } = vi.hoisted(() => ({ send: vi.fn() }));
vi.mock('$lib/api/adminCredentials', () => ({ credentialRequest: send }));

const BASE = '/api/v1/profile/credentials';
const actor = { token: 'token', userId: 'me', projectId: 'lab', admin: false, ready: true };
const DAY = 86_400_000;
const application = { id: 'app-1', project_id: 'lab', name: 'ci', description: '', expires_at: null, unrestricted: false, roles: [{ id: 'member-id', name: 'member' }], access_rules: [] };
const key = { id: 'key-1', project_id: 'lab', access: 'agw1', name: 's3', created_at: null, deletable: true };
const refused = (status: number, code: string) => new ApiError(status, code, code);

let options: ApiAccessOptions;
let onCreate: (body: Record<string, unknown>) => unknown;
beforeEach(() => {
	options = {
		blocked: null,
		context: { user_id: 'me', project_id: 'lab', project_name: 'Lab', roles: [{ id: 'admin-id', name: 'admin' }, { id: 'member-id', name: 'member' }] },
		services: ['compute'], endpoints: { auth_url: 'https://id.example.com/v3', region: 'R', s3_url: null },
		enabled: { applications: true, access_keys: true },
		confirmation: { recent: true, recent_until: 1, method: 'password', code_required: false },
		limits: { applications: 20, access_keys: 10, access_rules: 20, default_days: 90 },
	};
	onCreate = () => ({ ...application, id: 'app-new', secret: 'ONE-TIME' });
	send.mockReset().mockImplementation(async (path: string, _actor: unknown, method = 'GET', body?: Record<string, unknown>) => {
		if (path.endsWith('/options')) return structuredClone(options);
		if (method === 'POST') return onCreate(body!);
		if (method === 'DELETE') return undefined;
		if (path === `${BASE}/applications`) return { items: [application] };
		if (path === `${BASE}/access-keys`) return { items: [key] };
		return application;
	});
});
const sent = (method: string) => send.mock.calls.filter(call => call[2] === method);
async function ready() {
	const ctrl = createApiAccessController();
	ctrl.setAuthority(actor, 'me/lab');
	await vi.waitFor(() => { expect(ctrl.options).not.toBeNull(); expect(ctrl.rows.key).toHaveLength(1); });
	return ctrl;
}
async function opened(kind: 'application' | 'key' = 'application') {
	const ctrl = await ready();
	await ctrl.open(kind); ctrl.draft.name = ' ci ';
	return ctrl;
}

describe('the lists', () => {
	it('asks nothing before the session is verified and drops everything with the project', async () => {
		const ctrl = createApiAccessController();
		ctrl.setAuthority({ ...actor, ready: false }, 'me/lab');
		expect(send).not.toHaveBeenCalled();
		ctrl.setAuthority(actor, 'me/lab');
		await vi.waitFor(() => expect(ctrl.rows.application).toHaveLength(1));
		send.mockImplementation(() => new Promise(() => {}));
		ctrl.setAuthority({ ...actor, projectId: 'other' }, 'me/other');
		expect(ctrl.rows).toEqual({}); expect(ctrl.options).toBeNull();
	});
	it('keeps one list when the other cannot be read', async () => {
		const respond = send.getMockImplementation()!;
		send.mockImplementation(async (path: string, ...rest: unknown[]) => { if (path.endsWith('/access-keys')) throw refused(503, 'credential_unavailable'); return respond(path, ...rest); });
		const ctrl = createApiAccessController(); ctrl.setAuthority(actor, 'me/lab');
		await vi.waitFor(() => expect(ctrl.listErrors.key).toBe(t('apiAccess.error.unavailable')));
		await vi.waitFor(() => expect(ctrl.rows.application).toHaveLength(1));
		expect(ctrl.rows.key).toBeUndefined();
	});
	it('removes a row only after the server deleted it', async () => {
		const ctrl = await ready();
		send.mockRejectedValueOnce(refused(409, 'credential_key_in_use'));
		await ctrl.remove('key', 'key-1');
		expect(ctrl.actionError).toBe(t('apiAccess.error.keyInUse')); expect(ctrl.rows.key).toHaveLength(1);
		await ctrl.remove('key', 'key-1');
		expect(ctrl.rows.key).toEqual([]); expect(ctrl.actionError).toBe('');
	});
});

describe('issuing', () => {
	it('starts with 90 days and without an administrator role, and names no owner', async () => {
		const ctrl = await opened();
		expect(ctrl.draft.role_ids).toEqual(['member-id']);
		await ctrl.submit();
		const [path, , , body] = sent('POST')[0];
		expect(path).toBe(`${BASE}/applications`);
		expect(body).toMatchObject({ name: 'ci', role_ids: ['member-id'], unrestricted: false, access_rules: [] });
		expect(Math.round((Date.parse(body.expires_at) - Date.now()) / DAY)).toBe(90);
		expect(body).not.toHaveProperty('confirmation'); expect(JSON.stringify(body)).not.toMatch(/user_id|project_id|never_expires/);
	});
	it('shows the secret once and keeps it nowhere else', async () => {
		const ctrl = await opened(); await ctrl.submit();
		expect(ctrl.issued?.row.secret).toBe('ONE-TIME'); expect(ctrl.creating).toBeNull();
		await vi.waitFor(() => expect(send.mock.calls.filter(call => call[0] === `${BASE}/applications` && !call[2])).toHaveLength(2));
		expect(JSON.stringify([ctrl.rows, ctrl.draft, ctrl.viewed])).not.toContain('ONE-TIME');
		ctrl.close();
		expect(ctrl.issued).toBeNull();
	});
	it('keeps a shown secret over a verification pause, but not over another project', async () => {
		const ctrl = await opened(); await ctrl.submit();
		ctrl.setAuthority({ ...actor, ready: false }, 'me/lab'); ctrl.setAuthority(actor, 'me/lab');
		expect(ctrl.issued?.row.secret).toBe('ONE-TIME');
		ctrl.setAuthority(actor, 'me/other');
		expect(ctrl.issued).toBeNull();
	});
	it('discards a secret that arrives after the project changed', async () => {
		const late = Promise.withResolvers<unknown>(); onCreate = () => late.promise;
		const ctrl = await opened(); const pending = ctrl.submit();
		ctrl.setAuthority(actor, 'me/other'); late.resolve({ ...application, secret: 'LATE' }); await pending;
		expect(ctrl.issued).toBeNull();
	});
	it('refuses an empty name, no role, a past date and a rule without a path before asking', async () => {
		const ctrl = await opened();
		ctrl.draft.name = '  '; await ctrl.submit(); expect(ctrl.formError).toBe(t('apiAccess.error.name'));
		ctrl.draft.name = 'x'; ctrl.draft.role_ids = []; await ctrl.submit(); expect(ctrl.formError).toBe(t('apiAccess.error.roles'));
		ctrl.draft.role_ids = ['member-id']; ctrl.draft.lifetime = 'date'; ctrl.draft.date = '2020-01-01T00:00'; await ctrl.submit(); expect(ctrl.formError).toBe(t('apiAccess.error.date'));
		ctrl.draft.lifetime = '30'; ctrl.draft.rules = [{ service: 'compute', method: 'GET', path: 'servers' }]; await ctrl.submit(); expect(ctrl.formError).toBe(t('apiAccess.error.rule'));
		expect(sent('POST')).toEqual([]);
	});
	it('says so explicitly when nothing expires, and sends no rules with the dangerous choice', async () => {
		const ctrl = await opened();
		Object.assign(ctrl.draft, { lifetime: 'never', unrestricted: true, rules: [{ service: 'compute', method: 'GET', path: '/x' }] });
		await ctrl.submit();
		expect(sent('POST')[0][3]).toMatchObject({ never_expires: true, unrestricted: true, access_rules: [] });
		expect(sent('POST')[0][3]).not.toHaveProperty('expires_at');
	});
	it('sends only a name for an S3 key', async () => {
		onCreate = () => ({ ...key, id: 'key-new', secret: 'S3-SECRET' });
		const ctrl = await opened('key'); await ctrl.submit();
		expect(sent('POST')[0].slice(0, 1).concat(sent('POST')[0][3])).toEqual([`${BASE}/access-keys`, { name: 'ci' }]);
		expect(ctrl.issued).toMatchObject({ kind: 'key', row: { access: 'agw1', secret: 'S3-SECRET' } });
	});
	it('reloads the list when the outcome is unknown and never sends twice', async () => {
		const ctrl = await opened(); onCreate = () => { throw refused(502, 'credential_outcome_unknown'); };
		const before = send.mock.calls.length; await ctrl.submit();
		expect(ctrl.formError).toBe(t('apiAccess.error.unknownOutcome')); expect(sent('POST')).toHaveLength(1);
		expect(send.mock.calls.slice(before).map(call => call[0])).toEqual([`${BASE}/applications`, `${BASE}/applications`]);
	});
	it('is closed with a reason when an administrator turned it off or the sign-in cannot issue', async () => {
		options.enabled.access_keys = false;
		const ctrl = await ready();
		expect(ctrl.canCreate('key')).toBe(false); expect(ctrl.canCreate('application')).toBe(true);
		expect(ctrl.refusal('key')).toBe(t('apiAccess.error.disabled'));
		options.blocked = 'credential_delegated_sign_in'; await ctrl.load();
		expect(ctrl.canCreate('application')).toBe(false); expect(ctrl.refusal('application')).toBe(t('apiAccess.error.delegated'));
		await ctrl.open('application'); expect(ctrl.creating).toBeNull();
	});
});

describe('proof of presence', () => {
	const old = (method: 'password' | 'sign_in', code_required: boolean | null = false) => { options.confirmation = { recent: false, recent_until: null, method, code_required }; };
	it('asks for what the account needs', async () => {
		old('password'); expect((await opened()).proof).toBe('password');
		old('password', true); expect((await opened()).proof).toBe('code');
		old('sign_in'); const ctrl = await opened(); expect(ctrl.proof).toBe('sign_in');
		await ctrl.submit(); expect(sent('POST')).toEqual([]);
	});
	it('notices that the recent sign-in ended after the page was opened', async () => {
		const ctrl = await ready(); old('password'); await ctrl.open('application');
		expect(ctrl.proof).toBe('password');
	});
	it('sends the confirmation once, asks for a code when the server wants one, and forgets a wrong value', async () => {
		old('password'); const ctrl = await opened();
		await ctrl.submit(); expect(ctrl.formError).toBe(t('apiAccess.error.passwordRequired')); expect(sent('POST')).toEqual([]);
		ctrl.draft.password = 'typed-value'; onCreate = () => { throw refused(403, 'credential_code_required'); };
		await ctrl.submit(); expect(ctrl.proof).toBe('code'); expect(ctrl.draft.password).toBe('typed-value');
		ctrl.draft.code = ' 123456 '; onCreate = () => { throw refused(403, 'credential_confirmation_failed'); };
		await ctrl.submit();
		expect(sent('POST')[1][3].confirmation).toEqual({ password: 'typed-value', code: '123456' });
		expect([ctrl.draft.password, ctrl.draft.code]).toEqual(['', '']); expect(ctrl.formError).toBe(t('apiAccess.error.confirmationFailed'));
		expect(ctrl.draft.name).toBe(' ci ');
	});
});
