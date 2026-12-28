import { describe, expect, it } from 'vitest';
import { LOCALES } from '$lib/i18n/locales';
import { mcpReference, commonErrorsFor, type McpTool } from './reference';
import { connectionVerdict, requirementsFor, roleVerdict, toolVerdict } from './permissions';
import { MCP_SERVICE_IDS } from './services';
import { SCREEN_LABEL_KEYS, screenLabel } from './screens';
import { refMessages } from '../ref';
import { docsTabFor, mcpPages } from '../ref/pages';

const tools = mcpReference.services.flatMap((service) => service.tools);
const tool = (name: string): McpTool => tools.find((item) => item.name === name)!;
const keys = (value: object, prefix = ''): string[] => Object.entries(value).flatMap(([key, item]) =>
	typeof item === 'object' && item ? keys(item, `${prefix}${key}.`) : [`${prefix}${key}`]);

describe('generated MCP reference', () => {
	it('has a page for exactly the services that have tools, in a fixed order', () => {
		expect(mcpReference.services.map(({ id }) => id)).toEqual([...MCP_SERVICE_IDS]);
		expect(mcpReference.services.every(({ tools: list }) => list.length > 0)).toBe(true);
		expect(new Set(tools.map(({ name }) => name)).size).toBe(tools.length);
	});

	it('documents every tool completely', () => {
		for (const item of tools) {
			expect(item.name).toMatch(/^afterglow_[a-z0-9_]+$/);
			expect(item.description.length).toBeGreaterThan(10);
			expect(item.params.length).toBeGreaterThan(0);
			expect(item.example).toMatchObject({ method: 'tools/call', params: { name: item.name } });
			expect(item.scope).toBe(item.effect === 'write' ? 'mcp:write' : 'mcp:read');
			expect(item.confirmation === null).toBe(item.effect === 'read');
		}
	});

	it('links only to console screens that have a label', () => {
		for (const href of new Set(tools.flatMap(({ console }) => (console ? [console] : [])))) expect(href in SCREEN_LABEL_KEYS).toBe(true);
		expect(screenLabel('/dashboard/volumes', 'en')).toBe('Volumes');
	});

	it('lists only the common errors that can happen to a tool', () => {
		expect(commonErrorsFor(tool('afterglow_vm_list')).map(({ id }) => id)).not.toContain('confirmation');
		expect(commonErrorsFor(tool('afterglow_reservation_create')).map(({ id }) => id)).toContain('confirmation');
	});
});

describe('MCP tab strings', () => {
	it.each(LOCALES)('translate every string in %s', (locale) => {
		const reference = keys(refMessages.ko).sort();
		expect(keys(refMessages[locale]).sort()).toEqual(reference);
		for (const value of Object.values(refMessages[locale])) expect(value).not.toBe('');
		if (locale !== 'ko') expect(refMessages[locale].mcpSummary).not.toBe(refMessages.ko.mcpSummary);
	});

	it('keeps placeholders intact in every language', () => {
		for (const locale of LOCALES) {
			expect(refMessages[locale].ovCatalogueBody).toContain('{latest}');
			expect(refMessages[locale].selSelected).toMatch(/\{n\}.*\{total\}|\{total\}.*\{n\}/);
			expect(refMessages[locale].selProject).toContain('{name}');
			expect(refMessages[locale].clMore).toContain('{n}');
		}
	});

	it('builds real URLs for the tabs and pages', () => {
		const url = new URL('https://example.test/docs/reference/mcp?lang=ja');
		expect(docsTabFor('/docs')).toBe('guide');
		expect(docsTabFor('/docs/nova')).toBe('guide');
		expect(docsTabFor('/docs/reference/mcp/compute')).toBe('mcp');
		expect(docsTabFor('/docs/changelog')).toBe('changelog');
		const pages = mcpPages('ja', url);
		expect(pages[0].href).toBe('/docs/reference/mcp?lang=ja');
		expect(pages.map(({ href }) => href.split('?')[0])).toContain('/docs/reference/mcp/network');
	});
});

describe('permission check', () => {
	const writer = { id: 'p', name: 'P', can_write: true, service_permissions: { waygate: ['waygate-inventory_reader'] }, service_errors: {} };
	const reader = { ...writer, can_write: false };
	const connection = { id: 'c', name: 'Key', source: 'personal_token', access_level: 'manage', status: 'active', catalogue_version: 3, projects: [{ id: 'p', name: 'P', operations: ['read', 'create', 'update'] }] };
	const services = {};

	it('requires the project role, then the service authorization', () => {
		expect(roleVerdict(tool('afterglow_vm_delete'), writer, ['member'], services)).toBe('allowed');
		expect(roleVerdict(tool('afterglow_vm_delete'), reader, ['reader'], services)).toBe('role');
		expect(roleVerdict(tool('afterglow_vm_delete'), { id: 'p', name: 'P' }, [], services)).toBe('unknown');
		expect(roleVerdict(tool('afterglow_identity_project_member_list'), writer, ['member'], services)).toBe('admin_role');
		expect(roleVerdict(tool('afterglow_identity_project_member_list'), writer, ['project_admin'], services)).toBe('allowed');
		expect(roleVerdict(tool('afterglow_waygate_server_list'), writer, ['member'], {})).toBe('allowed');
		expect(roleVerdict(tool('afterglow_waygate_server_create'), writer, ['member'], {})).toBe('service_permission');
		expect(roleVerdict(tool('afterglow_waygate_server_list'), writer, ['member'], { waygate: false })).toBe('service_off');
	});

	it('checks the connection: status, expiry, catalogue, scope, project and consented operation', () => {
		const create = tool('afterglow_vm_create');
		expect(connectionVerdict(create, connection, 'p')).toBe('allowed');
		expect(connectionVerdict(create, { ...connection, status: 'revoked' }, 'p')).toBe('inactive');
		expect(connectionVerdict(create, { ...connection, expires_at: '2020-01-01T00:00:00Z' }, 'p')).toBe('expired');
		expect(connectionVerdict(tool('afterglow_reservation_create'), { ...connection, catalogue_version: 1 }, 'p')).toBe('catalogue');
		expect(connectionVerdict(create, { ...connection, access_level: 'read' }, 'p')).toBe('scope');
		expect(connectionVerdict(create, connection, 'other')).toBe('project');
		expect(connectionVerdict(create, { ...connection, projects: [{ id: 'p', name: 'P', operations: ['read'] }] }, 'p')).toBe('operation');
		expect(connectionVerdict(create, { ...connection, projects: [{ id: 'p', name: 'P' }] }, 'p')).toBe('unknown');
	});

	it('never lets a connection exceed the role', () => {
		const context = { project: reader, roles: ['reader'], services, connections: [connection], projectId: 'p' };
		expect(toolVerdict(tool('afterglow_vm_delete'), context).verdict).toBe('role');
		expect(toolVerdict(tool('afterglow_vm_list'), context)).toMatchObject({ verdict: 'allowed', connections: [connection] });
		expect(toolVerdict(tool('afterglow_vm_list'), { ...context, connections: [] }).verdict).toBe('no_connection');
	});

	it('summarizes what selected tools need', () => {
		const need = requirementsFor([tool('afterglow_vm_list'), tool('afterglow_reservation_create'), tool('afterglow_palimpsest_key_revoke')]);
		expect(need).toMatchObject({ scopes: ['mcp:read', 'mcp:write'], role: 'project_member', catalogueVersion: 3, servicePermissions: ['palimpsest-keys_admin'] });
		expect(need.operations).toEqual(['read', 'create', 'update']);
		expect(requirementsFor([tool('afterglow_vm_list')])).toMatchObject({ scopes: ['mcp:read'], role: 'project_reader' });
	});
});
