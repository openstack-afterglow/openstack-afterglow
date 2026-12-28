/** Display-only evaluation of what a signed-in user's role and MCP connections allow; the server decides again. */
import type { McpTool } from './reference';

export interface McpProjectRights {
	id: string;
	name: string;
	can_write?: boolean | null;
	service_permissions?: Record<string, string[]>;
	service_errors?: Record<string, string>;
}

export interface McpConnectionSummary {
	id: string;
	name: string;
	source: string;
	access_level: string;
	status: string;
	catalogue_version?: number;
	expires_at?: string | null;
	revoked_at?: string | null;
	projects?: { id: string; name: string; operations?: string[] }[];
}

export type Verdict =
	| 'allowed' | 'unknown' | 'role' | 'admin_role' | 'service_off' | 'service_permission'
	| 'inactive' | 'expired' | 'catalogue' | 'scope' | 'project' | 'operation' | 'no_connection';

export function roleVerdict(
	tool: McpTool,
	project: McpProjectRights | undefined,
	roles: readonly string[],
	services: Record<string, boolean | undefined>,
): Verdict {
	if (tool.serviceFlag && services[tool.serviceFlag] === false) return 'service_off';
	if (!project) return 'role';
	if (tool.role === 'project_admin' && !roles.some((role) => ['project_admin', 'project_owner'].includes(role.toLowerCase()))) return 'admin_role';
	if (tool.role === 'project_member') {
		if (project.can_write === false) return 'role';
		if (project.can_write !== true) return 'unknown';
	}
	if (tool.servicePermission) {
		const service = tool.servicePermission.split('-', 1)[0];
		if (project.service_errors?.[service]) return 'unknown';
		if (!project.service_permissions) return 'unknown';
		const granted = project.service_permissions[service];
		if (!granted) return 'service_off';
		if (!granted.includes(tool.servicePermission)) return 'service_permission';
	}
	return 'allowed';
}

export function connectionVerdict(tool: McpTool, connection: McpConnectionSummary, projectId: string, now = Date.now()): Verdict {
	if (connection.status !== 'active' || connection.revoked_at) return 'inactive';
	if (connection.expires_at && Date.parse(connection.expires_at) <= now) return 'expired';
	if ((connection.catalogue_version ?? 1) < tool.catalogueVersion) return 'catalogue';
	if (tool.scope === 'mcp:write' && connection.access_level !== 'manage') return 'scope';
	const project = connection.projects?.find(({ id }) => id === projectId);
	if (!project) return 'project';
	if (tool.operation) {
		if (!project.operations?.length) return 'unknown';
		if (!project.operations.includes(tool.operation)) return 'operation';
	}
	return 'allowed';
}

/** Role first (no connection can exceed it), then the best of the chosen connections. */
export function toolVerdict(
	tool: McpTool,
	context: {
		project: McpProjectRights | undefined;
		roles: readonly string[];
		services: Record<string, boolean | undefined>;
		connections: McpConnectionSummary[];
		projectId: string;
	},
): { verdict: Verdict; connections: McpConnectionSummary[] } {
	const role = roleVerdict(tool, context.project, context.roles, context.services);
	if (role !== 'allowed' && role !== 'unknown') return { verdict: role, connections: [] };
	const rated = context.connections.map((connection) => ({ connection, verdict: connectionVerdict(tool, connection, context.projectId) }));
	const allowed = rated.filter(({ verdict }) => verdict === 'allowed').map(({ connection }) => connection);
	if (allowed.length) return { verdict: role, connections: allowed };
	if (!rated.length) return { verdict: 'no_connection', connections: [] };
	// The most actionable reason is the one furthest along the checks.
	const order: Verdict[] = ['inactive', 'expired', 'project', 'catalogue', 'scope', 'operation', 'unknown'];
	return { verdict: rated.map(({ verdict }) => verdict).sort((a, b) => order.indexOf(b) - order.indexOf(a))[0], connections: [] };
}

export interface Requirements {
	scopes: string[];
	role: McpTool['role'];
	operations: string[];
	catalogueVersion: number;
	servicePermissions: string[];
}

export function requirementsFor(tools: McpTool[]): Requirements {
	const rank = ['project_reader', 'project_member', 'project_admin'] as const;
	const unique = (values: (string | null)[]) => [...new Set(values.filter((value): value is string => value !== null))].sort();
	return {
		scopes: tools.some(({ scope }) => scope === 'mcp:write') ? ['mcp:read', 'mcp:write'] : ['mcp:read'],
		role: rank[Math.max(0, ...tools.map(({ role }) => rank.indexOf(role)))],
		operations: (['read', 'create', 'update'] as const).filter((operation) => tools.some((tool) => tool.operation === operation)),
		catalogueVersion: Math.max(1, ...tools.map(({ catalogueVersion }) => catalogueVersion)),
		servicePermissions: unique(tools.map(({ servicePermission }) => servicePermission)),
	};
}
