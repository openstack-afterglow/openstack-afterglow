import { grantLumen, setVerifiedLumenActor } from './lumenPermissionFixture';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import type { DirectorySkill, Skill, SkillPreview } from '$lib/api/skillDirectory';
import ChatExtensionsManager from '../ChatExtensionsManager.svelte';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: { get, post } }));

const item: DirectorySkill = {
	id: 'sample/skills/readable', source: 'sample/skills', skill_id: 'readable', name: 'Readable docs', installs: 1200,
	install_command: 'npx skills add sample/skills --skill readable', page_url: 'https://skills.sh/sample/skills/readable'
};
const preview: SkillPreview = {
	source: item.source, skill_id: item.skill_id, name: item.name, description: 'Checks document structure.',
	instructions_preview: 'Review the document headings.', instruction_chars: 29, size_limit: 20_000,
	content_digest: 'a'.repeat(64), source_url: 'https://github.com/sample/skills/blob/main/readable/SKILL.md',
	license: 'MIT', importable: true, blockers: [], warnings: ['scripts_not_imported'], existing_skill_id: null
};
const imported: Skill = {
	id: 5, name: preview.name, description: preview.description, scope: 'private', instructions: preview.instructions_preview,
	is_active: true, source_ref: 'skills.sh:sample/skills#readable', source_digest: preview.content_digest
};
let active: boolean;
let latestPreview: SkillPreview;
let rows: Skill[];

function mount(admin = false) {
	setVerifiedLumenActor({
		token: 'token', accessExpiresAt: null, userId: 'user-1', username: 'tester', projectId: 'project-1',
		projectName: 'Project', availableProjects: [], roles: [], isSystemAdmin: admin, federated: false,
		domainId: 'domain-1', domainName: 'Domain', identityDomainId: 'domain-1', identityDomainName: 'Domain', isDomainManager: false
	});
	grantLumen('lumen-assets_editor');
	return render(ChatExtensionsManager, { base: admin ? '/api/v1/chat/admin' : '/api/v1/chat', only: 'skills' });
}

async function openDirectory() {
	await fireEvent.click(await screen.findByRole('button', { name: '스킬 디렉터리' }));
	return within(screen.getByRole('dialog', { name: '스킬 디렉터리' }));
}

async function searchAndPreview() {
	const dialog = within(screen.getByRole('dialog', { name: '스킬 디렉터리' }));
	await fireEvent.input(dialog.getByRole('searchbox'), { target: { value: 'readable docs' } });
	await fireEvent.click(dialog.getByRole('button', { name: '검색' }));
	await fireEvent.click(await dialog.findByRole('button', { name: 'Readable docs 미리보기' }));
	await dialog.findByText(preview.instructions_preview);
}

beforeEach(() => {
	vi.resetAllMocks();
	active = true;
	latestPreview = preview;
	rows = [];
	get.mockImplementation(async (path: string) => {
		if (path.endsWith('/directory/status')) return { enabled: active, sources: ['skills.sh'] };
		if (path.includes('/directory/search?')) return { query: 'readable docs', items: [item] };
		if (path.includes('/directory/resolve?')) return { kind: 'command', source: item.source, skill_id: item.skill_id, items: [item] };
		if (path.includes('/directory/preview?')) return latestPreview;
		if (/\/skills(?:\?|$)/.test(path)) return rows;
		return [];
	});
	post.mockImplementation(async (path: string) => {
		const skill = { ...imported, scope: path.includes('/admin/') ? 'global' : 'private' };
		rows = [skill];
		return skill;
	});
});

afterEach(cleanup);

describe('chat skill directory', () => {
	it('searches, previews the exact content and imports privately only after confirmation', async () => {
		mount();
		const dialog = await openDirectory();
		await searchAndPreview();
		expect(get).toHaveBeenCalledWith('/api/v1/chat/skills/directory/search?q=readable+docs', 'token', 'project-1', expect.any(Object));
		expect(dialog.getByText(preview.content_digest)).toBeTruthy();
		expect(dialog.getByText('스크립트는 가져오지 않습니다.')).toBeTruthy();
		expect(post).not.toHaveBeenCalled();
		await fireEvent.click(dialog.getByRole('button', { name: '확인하고 가져오기' }));
		await dialog.findByRole('heading', { name: '스킬을 가져왔습니다.' });
		expect(post).toHaveBeenCalledWith('/api/v1/chat/skills/directory/import', {
			source: item.source, skill_id: item.skill_id, content_digest: preview.content_digest
		}, 'token', 'project-1', expect.objectContaining({ replayOnUnauthorized: false }));
		await fireEvent.click(dialog.getAllByRole('button', { name: '닫기' }).at(-1)!);
		await screen.findByText('출처: skills.sh:sample/skills#readable');
	});

	it('will not import changed content before a new preview and confirmation', async () => {
		post.mockRejectedValueOnce(new ApiError(409, 'skill_changed'));
		mount();
		const dialog = await openDirectory();
		await searchAndPreview();
		await fireEvent.click(dialog.getByRole('button', { name: '확인하고 가져오기' }));
		await dialog.findByText(/미리보기 이후 스킬 내용이 변경되었습니다/);
		expect(dialog.queryByRole('button', { name: '확인하고 가져오기' })).toBeNull();
		latestPreview = { ...preview, content_digest: 'b'.repeat(64), instructions_preview: 'New instructions.' };
		await fireEvent.click(dialog.getByRole('button', { name: '다시 미리보기' }));
		await dialog.findByText('New instructions.');
		expect(post).toHaveBeenCalledTimes(1);
		await fireEvent.click(dialog.getByRole('button', { name: '확인하고 가져오기' }));
		expect(post.mock.lastCall?.[1].content_digest).toBe(latestPreview.content_digest);
	});

	it('blocks confirmation when the preview cannot be imported', async () => {
		latestPreview = { ...preview, importable: false, blockers: ['instructions_too_large'] };
		mount();
		const dialog = await openDirectory();
		await searchAndPreview();
		expect(dialog.getByText('지침이 최대 길이를 초과합니다.')).toBeTruthy();
		const confirm = dialog.getByRole<HTMLButtonElement>('button', { name: '확인하고 가져오기' });
		expect(confirm.disabled).toBe(true);
		await fireEvent.click(confirm);
		expect(post).not.toHaveBeenCalled();
	});

	it('hides the directory when status disables it but keeps manual entry', async () => {
		active = false;
		mount();
		await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/chat/skills/directory/status', 'token', 'project-1', expect.any(Object)));
		expect(screen.queryByRole('button', { name: '스킬 디렉터리' })).toBeNull();
		expect(screen.getByRole('button', { name: '+ 스킬 추가' })).toBeTruthy();
	});

	it('resolves pasted commands with personal reads but imports globally from admin settings', async () => {
		mount(true);
		const dialog = await openDirectory();
		await fireEvent.input(dialog.getByLabelText('설치 명령 또는 주소'), { target: { value: item.install_command } });
		await fireEvent.click(dialog.getByRole('button', { name: '스킬 찾기' }));
		await dialog.findByText(preview.instructions_preview);
		expect(get).toHaveBeenCalledWith(`/api/v1/chat/skills/directory/resolve?${new URLSearchParams({ input: item.install_command })}`,
			'token', 'project-1', expect.any(Object));
		expect(post).not.toHaveBeenCalled();
		await fireEvent.click(dialog.getByRole('button', { name: '확인하고 가져오기' }));
		await dialog.findByRole('heading', { name: '스킬을 가져왔습니다.' });
		expect(post.mock.lastCall?.[0]).toBe('/api/v1/chat/admin/skills/directory/import');
	});
});
