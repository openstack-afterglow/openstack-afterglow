/** Reference page ids in display order; `reference.test.ts` keeps them equal to the generated data. */
export const MCP_SERVICE_IDS = [
	'platform', 'compute', 'reservations', 'storage', 'network', 'load_balancer', 'dns', 'file_storage',
	'object_storage', 'database', 'key_manager', 'k3s', 'waygate', 'palimpsest', 'orchestration', 'identity',
] as const;

export type McpServiceId = (typeof MCP_SERVICE_IDS)[number];

export const isMcpServiceId = (value: string): value is McpServiceId => (MCP_SERVICE_IDS as readonly string[]).includes(value);
