import { ApiError } from '$lib/api/errors';
import type { ApiAccessOptions, IssuedAccessKey, IssuedApplication, OwnAccessKey, OwnApplication } from '$lib/types/apiAccess';
import type { MockupProfileId } from './contracts';
import { getMockupState } from './state';

const BASE = '/api/v1/profile/credentials';
const SWITCH = '/api/v1/admin/self-service-credentials';
const LIMITS = { applications: 20, access_keys: 10, access_rules: 20, default_days: 90 };
const ROLES = [
	{ id: 'mock-role-member', name: 'member', implies: ['mock-role-reader'] },
	{ id: 'mock-role-reader', name: 'reader' },
];
const refused = (status: number, code: string) => new ApiError(status, code, code);

/** The person's own API access in the tutorial. Values are made up and work nowhere. */
export function mockApiAccess(method: string, path: string, body: unknown, profile: MockupProfileId, projectId?: string): unknown | undefined {
	const state = getMockupState();
	const access = state.apiAccess;
	if (path === SWITCH && profile === 'admin') {
		if (method === 'PUT') Object.assign(access.enabled, body);
		return method === 'GET' || method === 'PUT' ? { ...access.enabled } : undefined;
	}
	if (!path.startsWith(`${BASE}/`)) return undefined;
	const project = state.projects.find(item => item.id === projectId) ?? state.projects.find(item => item.id === state.selectedProjectId);
	const project_id = projectId ?? project?.id ?? state.selectedProjectId;
	const [collection, id, ...rest] = path.slice(BASE.length + 1).split('/').map(decodeURIComponent);
	if (rest.length) return undefined;

	if (collection === 'options' && method === 'GET' && !id) {
		return {
			blocked: null,
			context: { user_id: 'mock-user-1', user_name: 'demo-user', project_id, project_name: project?.name ?? project_id, roles: ROLES.map(role => ({ ...role })) },
			services: ['compute', 'identity', 'image', 'network', 'volumev3'],
			endpoints: { auth_url: 'https://keystone.example.invalid/v3', region: 'RegionOne', s3_url: 'https://s3.example.invalid' },
			enabled: { ...access.enabled },
			confirmation: { recent: true, recent_until: Math.floor(Date.now() / 1000) + 600, method: 'password', code_required: false },
			limits: { ...LIMITS },
		} satisfies ApiAccessOptions;
	}
	if (collection === 'applications') {
		const own = access.applications.filter(item => item.project_id === project_id);
		if (method === 'GET' && !id) return { items: own.map(item => ({ ...item })) };
		if (method === 'POST' && !id) return createApplication(body, project_id);
		const existing = own.find(item => item.id === id);
		if (!existing) throw refused(404, 'credential_not_found');
		if (method === 'GET') return { ...existing };
		if (method === 'DELETE') { access.applications = access.applications.filter(item => item !== existing); return {}; }
	}
	if (collection === 'access-keys') {
		const own = access.keys.filter(item => item.project_id === project_id);
		if (method === 'GET' && !id) return { items: own.map(item => ({ ...item })) };
		if (method === 'POST' && !id) return createKey(body, project_id);
		const existing = own.find(item => item.id === id);
		if (!existing || method !== 'DELETE') throw refused(404, 'credential_not_found');
		if (!existing.deletable) throw refused(409, 'credential_key_in_use');
		access.keys = access.keys.filter(item => item !== existing);
		return {};
	}
	return undefined;
}

function named(body: unknown): Record<string, unknown> & { name: string } {
	const value = (body ?? {}) as Record<string, unknown>;
	if (typeof value.name !== 'string' || !value.name.trim() || value.name.length > 100) throw refused(422, 'credential_invalid_input');
	return value as Record<string, unknown> & { name: string };
}

function createApplication(body: unknown, project_id: string): IssuedApplication {
	const access = getMockupState().apiAccess, value = named(body);
	if (!access.enabled.applications) throw refused(403, 'credential_issuing_disabled');
	const wanted = Array.isArray(value.role_ids) ? value.role_ids : [];
	if (!wanted.length) throw refused(422, 'credential_invalid_input');
	if (wanted.some(id => !ROLES.some(role => role.id === id))) throw refused(403, 'credential_scope_denied');
	if (access.applications.some(item => item.name === value.name)) throw refused(409, 'credential_conflict');
	if (access.applications.length >= LIMITS.applications) throw refused(409, 'credential_limit_reached');
	// Keystone adds the roles that a chosen role contains.
	const held = new Set(wanted.flatMap(id => [id, ...(ROLES.find(role => role.id === id)?.implies ?? [])]));
	const created: OwnApplication = {
		id: `mock-own-app-${++access.issued}`, project_id, name: value.name, description: String(value.description ?? ''),
		expires_at: value.never_expires === true ? null : String(value.expires_at ?? new Date(Date.now() + LIMITS.default_days * 86_400_000).toISOString()),
		unrestricted: value.unrestricted === true, roles: ROLES.filter(role => held.has(role.id)).map(({ id, name }) => ({ id, name })),
		access_rules: Array.isArray(value.access_rules) ? value.access_rules : [],
	};
	access.applications.push(created);
	return { ...created, secret: `mock-secret-${created.id}` };
}

function createKey(body: unknown, project_id: string): IssuedAccessKey {
	const access = getMockupState().apiAccess, { name } = named(body);
	if (!access.enabled.access_keys) throw refused(403, 'credential_issuing_disabled');
	if (access.keys.filter(item => item.deletable).length >= LIMITS.access_keys) throw refused(409, 'credential_limit_reached');
	const id = `mock-own-key-${++access.issued}`;
	const created: OwnAccessKey = { id, project_id, access: `agwmock${access.issued}`, name, created_at: new Date().toISOString(), deletable: true };
	access.keys.push(created);
	return { ...created, secret: `mock-secret-${id}` };
}
