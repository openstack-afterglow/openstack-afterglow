/** Typed view of `reference.json`, generated from the backend registry (never edit it by hand). */
import data from './reference.json';
import type { McpServiceId } from './services';

export type McpOperation = 'read' | 'create' | 'update';
export type McpRole = 'project_reader' | 'project_member' | 'project_admin';

export interface McpParam {
	name: string;
	type: string;
	required: boolean;
	constraints?: string[];
	description?: string;
}

export interface McpTool {
	name: string;
	description: string;
	effect: 'read' | 'write';
	scope: 'mcp:read' | 'mcp:write';
	operation: McpOperation | null;
	role: McpRole;
	servicePermission: string | null;
	serviceFlag: string | null;
	destructive: boolean;
	confirmation: 'two_step' | 'direct' | null;
	catalogueVersion: number;
	timeoutSeconds: number;
	maxResultBytes: number;
	params: McpParam[];
	results: { name: string; type: string }[];
	example: object;
	console: string | null;
}

export interface McpService {
	id: McpServiceId;
	errors: string[];
	tools: McpTool[];
}

export interface McpCommonError {
	id: 'token' | 'rate' | 'unavailable' | 'catalogue' | 'consent' | 'timeout' | 'size' | 'held' | 'dispatch' | 'unknown' | 'confirmation';
	applies: 'all' | 'write' | 'confirm' | 'catalogue';
	message: string;
}

export const mcpReference = data as unknown as {
	registryVersion: string;
	catalogue: { legacy: number; latest: number; features: Record<string, string[]> };
	commonErrors: McpCommonError[];
	services: McpService[];
};

export const shortToolName = (name: string): string => name.replace(/^afterglow_/, '');

export function commonErrorsFor(tool: McpTool): McpCommonError[] {
	return mcpReference.commonErrors.filter(({ applies }) =>
		applies === 'all'
		|| (applies === 'write' && tool.effect === 'write')
		|| (applies === 'confirm' && tool.confirmation === 'two_step')
		|| (applies === 'catalogue' && tool.catalogueVersion > mcpReference.catalogue.legacy),
	);
}
