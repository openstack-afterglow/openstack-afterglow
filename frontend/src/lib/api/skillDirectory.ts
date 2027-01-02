import { api } from '$lib/api/client';

export interface Skill {
	id: number;
	scope: string;
	name: string;
	description: string | null;
	instructions: string;
	is_active: boolean;
	source_ref?: string | null;
	source_digest?: string | null;
}

export interface DirectorySkill {
	id: string;
	source: string;
	skill_id: string;
	name: string;
	installs: number | null;
	install_command: string;
	page_url: string;
}

type SkillReference = Pick<DirectorySkill, 'source' | 'skill_id'>;

export interface SkillPreview extends SkillReference {
	name: string;
	description: string | null;
	instructions_preview: string;
	instruction_chars: number;
	size_limit: number;
	content_digest: string;
	source_url: string;
	license: string | null;
	importable: boolean;
	blockers: string[];
	warnings: string[];
	existing_skill_id: number | null;
}

interface RequestScope {
	token: string;
	projectId?: string;
	signal: AbortSignal;
}

const directoryPath = '/api/v1/chat/skills/directory';

function read<T>(path: string, { token, projectId, signal }: RequestScope) {
	return api.get<T>(`${directoryPath}/${path}`, token, projectId, { signal, cache: 'no-store', replayOnUnauthorized: true });
}

export const skillDirectory = {
	status: (scope: RequestScope) => read<{ enabled: boolean; sources: string[] }>('status', scope),
	search: (query: string, scope: RequestScope) =>
		read<{ query: string; items: DirectorySkill[] }>(`search?${new URLSearchParams({ q: query })}`, scope),
	resolve: (input: string, scope: RequestScope) => read<{
		kind: 'command' | 'repo' | 'url' | 'skills_sh';
		source: string;
		skill_id: string | null;
		items: DirectorySkill[];
	}>(`resolve?${new URLSearchParams({ input })}`, scope),
	preview: ({ source, skill_id }: SkillReference, scope: RequestScope) =>
		read<SkillPreview>(`preview?${new URLSearchParams({ source, skill_id })}`, scope),
	import: ({ source, skill_id, content_digest }: SkillPreview, admin: boolean, { token, projectId, signal }: RequestScope) =>
		api.post<Skill>(`${admin ? '/api/v1/chat/admin/skills/directory' : directoryPath}/import`,
			{ source, skill_id, content_digest }, token, projectId, { signal, replayOnUnauthorized: false }),
};
