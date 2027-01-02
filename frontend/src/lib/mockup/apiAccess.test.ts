import { beforeEach, describe, expect, it } from 'vitest';
import { ApiError } from '$lib/api/errors';
import type { ApiAccessOptions, IssuedApplication, OwnAccessKey, OwnApplication } from '$lib/types/apiAccess';
import { mockApiAccess } from './apiAccess';
import { resetMockupState } from './state';

const BASE = '/api/v1/profile/credentials';
const SWITCH = '/api/v1/admin/self-service-credentials';
const call = (method: string, path: string, body: unknown = null, project = 'mock-project-1') => mockApiAccess(method, path, body, 'on', project);
const items = <T>(path: string, project?: string) => (call('GET', path, null, project) as { items: T[] }).items;
function codeOf(run: () => unknown) {
	try { run(); } catch (error) { return error instanceof ApiError ? error.code : undefined; }
	return 'no error';
}
beforeEach(() => resetMockupState());

describe('mockApiAccess', () => {
	it('issues with the contained role, keeps no secret and deletes', () => {
		const { context } = call('GET', `${BASE}/options`) as ApiAccessOptions;
		expect(context?.project_id).toBe('mock-project-1');
		const created = call('POST', `${BASE}/applications`, { name: 'tutorial-cli', role_ids: ['mock-role-member'] }) as IssuedApplication;
		expect(created.secret).toBeTruthy(); expect(created.roles.map(role => role.name)).toEqual(['member', 'reader']); expect(created.expires_at).toBeTruthy();
		expect(items<OwnApplication>(`${BASE}/applications`)).toHaveLength(1);
		expect(JSON.stringify(items(`${BASE}/applications`))).not.toContain(created.secret);
		expect(items(`${BASE}/applications`, 'mock-project-2')).toEqual([]);
		expect(codeOf(() => call('POST', `${BASE}/applications`, { name: 'tutorial-cli', role_ids: ['mock-role-member'] }))).toBe('credential_conflict');
		call('DELETE', `${BASE}/applications/${created.id}`);
		expect(codeOf(() => call('GET', `${BASE}/applications/${created.id}`))).toBe('credential_not_found');
	});
	it('keeps a key that another tool made', () => {
		const managed = items<OwnAccessKey>(`${BASE}/access-keys`)[0];
		expect(managed.deletable).toBe(false);
		expect(codeOf(() => call('DELETE', `${BASE}/access-keys/${managed.id}`))).toBe('credential_key_in_use');
	});
	it('follows the administrator switch, which only the administrator profile has', () => {
		expect(call('GET', SWITCH)).toBeUndefined();
		expect(mockApiAccess('PUT', SWITCH, { access_keys: false }, 'admin')).toEqual({ applications: true, access_keys: false });
		expect(codeOf(() => call('POST', `${BASE}/access-keys`, { name: 'n' }))).toBe('credential_issuing_disabled');
		expect(call('GET', '/api/v1/profile/me')).toBeUndefined();
	});
});
