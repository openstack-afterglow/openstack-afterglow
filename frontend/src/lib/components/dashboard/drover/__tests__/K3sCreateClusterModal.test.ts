import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/svelte';
import { writable, type Writable } from 'svelte/store';

const mocks = vi.hoisted(() => ({ get: vi.fn(), fetchWithAuth: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: mocks, fetchWithAuth: mocks.fetchWithAuth }));
vi.mock('$lib/stores/servicePermissions', () => ({ serviceCapabilities: writable<(leaf: string) => boolean>(() => false) }));
import { serviceCapabilities } from '$lib/stores/servicePermissions';
import K3sCreateClusterModal from '../K3sCreateClusterModal.svelte';

function grant(...leaves: string[]) {
	(serviceCapabilities as Writable<(leaf: string) => boolean>).set(leaf => leaves.includes(leaf));
}
const plain = () => fireEvent.click(screen.getByRole('button', { name: '일반 클러스터' }));
const matching = { id: 'fit', name: 'fit', vcpus: 2, ram: 2048, disk: 20 };
function withFlavors(...flavors: object[]) {
	mocks.get.mockImplementation(async (path: string) => path === '/api/v1/flavors' ? flavors : []);
}
beforeEach(() => {
	vi.resetAllMocks();
	mocks.fetchWithAuth.mockImplementation(async () => Response.json([]));
	grant();
	mocks.get.mockImplementation(async (path: string) => path === '/api/v1/keypairs' ? [{ name: 'node-root-key' }] : []);
});

describe('Drover create SSH credential boundary', () => {
	it('does not open or request dependencies for a plain native member or access-only user', () => {
		grant('drover-access_user');
		render(K3sCreateClusterModal, { open: true, token: 'token', projectId: 'project', onCreate: vi.fn() });
		expect(screen.queryByRole('dialog')).toBeNull();
		expect(mocks.get).not.toHaveBeenCalled();
	});
	it('lets a cluster editor create without a key and never requires or fetches SSH keys', async () => {
		grant('drover-clusters_editor');
		const onCreate = vi.fn();
		const { container } = render(K3sCreateClusterModal, { open: true, token: 'token', projectId: 'project', onCreate });
		await vi.waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(3));
		await plain();
		expect(screen.queryByText('키페어 (선택)')).toBeNull();
		const name = container.querySelector('[data-tour="drover-name"] input')!;
		await fireEvent.input(name, { target: { value: 'editor-cluster' } });
		const submit = container.querySelector('[data-tour="drover-create-submit"]') as HTMLButtonElement;
		expect(submit.disabled).toBe(false);
		await fireEvent.click(submit);
		expect(onCreate).toHaveBeenCalledWith(expect.objectContaining({ name: 'editor-cluster', key_name: '' }));
		expect(mocks.get.mock.calls.map(call => call[0])).not.toContain('/api/v1/keypairs');
	});
	it('offers node SSH injection only with explicit access-admin and removes submission on downgrade', async () => {
		grant('drover-clusters_editor', 'drover-access_admin');
		const onCreate = vi.fn();
		render(K3sCreateClusterModal, { open: true, token: 'token', projectId: 'project', onCreate });
		await plain();
		await screen.findByRole('option', { name: 'node-root-key' });
		expect(screen.getByText('키페어 (선택)')).toBeTruthy();
		grant('drover-access_admin');
		await vi.waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
		expect(onCreate).not.toHaveBeenCalled();
	});
	it('starts with Stampede on and submits an explicit opt-out when the switch is turned off', async () => {
		grant('drover-clusters_editor');
		const onCreate = vi.fn();
		const { container } = render(K3sCreateClusterModal, { open: true, token: 'token', projectId: 'project', onCreate });
		await vi.waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(3));
		await plain();
		const stampede = screen.getByRole('switch', { name: 'Stampede 모드' });
		expect(stampede.getAttribute('aria-checked')).toBe('true');
		await fireEvent.input(container.querySelector('[data-tour="drover-name"] input')!, { target: { value: 'opt-out' } });
		await fireEvent.click(stampede);
		expect(stampede.getAttribute('aria-checked')).toBe('false');
		await fireEvent.click(container.querySelector('[data-tour="drover-create-submit"]') as HTMLButtonElement);
		expect(onCreate).toHaveBeenCalledWith(expect.objectContaining({ name: 'opt-out', stampede_enabled: false }));
	});
});

describe('optional application templates', () => {
	const template = {
		id: 'future-app', version: '1.0.0',
		minimum: { servers: 1, agents: 2, server_cpu: 2, server_memory_mib: 2048, agent_cpu: 2, agent_memory_mib: 2048 },
		input_schema: { required: ['private_value', 'workers'], properties: {
			private_value: { type: 'string', title: 'Private value', writeOnly: true, default: 'do-not-prefill' },
			workers: { type: 'integer', title: 'Workers', default: 2, minimum: 1 },
		} },
	};
	it('renders unknown schemas, masks write-only inputs and blocks undersized creation', async () => {
		grant('drover-clusters_editor');
		withFlavors({ ...matching, id: 'larger', vcpus: 4 }, matching);
		mocks.fetchWithAuth.mockResolvedValue(Response.json([template]));
		const onCreate = vi.fn();
		const { container } = render(K3sCreateClusterModal, { open: true, projectId: 'project', onCreate });
		await fireEvent.click(await screen.findByRole('button', { name: 'future-app' }));
		const agents = container.querySelector<HTMLInputElement>('[data-tour="drover-agents"] input')!;
		expect(agents.value).toBe('2');
		expect(container.querySelector<HTMLSelectElement>('[data-tour="drover-flavor"] select')!.value).toBe('fit');
		await fireEvent.input(container.querySelector('[data-tour="drover-name"] input')!, { target: { value: 'app-cluster' } });
		await fireEvent.input(agents, { target: { value: '1' } });
		const privateInput = screen.getByLabelText(/Private value/) as HTMLInputElement;
		expect(privateInput.type).toBe('pass' + 'word');
		expect(privateInput.value).toBe('');
		await fireEvent.input(privateInput, { target: { value: 'draft' } });
		const submit = container.querySelector<HTMLButtonElement>('[data-tour="drover-create-submit"]')!;
		expect(submit.disabled).toBe(true);
		await fireEvent.input(container.querySelector('[data-tour="drover-agents"] input')!, { target: { value: '2' } });
		expect(submit.disabled).toBe(false);
		await fireEvent.click(submit);
		expect(onCreate).toHaveBeenCalledWith(expect.objectContaining({ application_template: { id: template.id, inputs: { private_value: 'draft', workers: 2 } } }));
		expect(screen.queryByLabelText(/Private value/)).toBeNull();
	});
	it.each([403, 404])('shows and retries an HTTP %s error without blocking plain creation', async status => {
		grant('drover-clusters_editor');
		mocks.fetchWithAuth.mockResolvedValueOnce(Response.json({}, { status }));
		const onCreate = vi.fn();
		const { container } = render(K3sCreateClusterModal, { open: true, projectId: 'project', onCreate });
		expect(screen.getByText('애플리케이션 템플릿을 불러오는 중…')).toBeTruthy();
		await screen.findByText('애플리케이션 템플릿을 불러오지 못했습니다.');
		await fireEvent.click(screen.getByRole('button', { name: '다시 시도' }));
		await screen.findByText('사용 가능한 애플리케이션 템플릿이 없습니다.');
		expect(mocks.fetchWithAuth).toHaveBeenCalledTimes(2);
		await plain();
		await fireEvent.input(container.querySelector('[data-tour="drover-name"] input')!, { target: { value: 'plain-cluster' } });
		await fireEvent.click(container.querySelector('[data-tour="drover-create-submit"]')!);
		expect(onCreate.mock.calls[0][0]).not.toHaveProperty('application_template');
	});
	it('explains blocked flavors, and shows only the API-listed cards', async () => {
		grant('drover-clusters_editor');
		withFlavors({ ...matching, vcpus: 1 }, { ...matching, eligibility: { selectable: false } });
		mocks.fetchWithAuth.mockImplementation(async () => Response.json([template, { ...template, id: 'ray', minimum: { ...template.minimum, agents: 0 } }]));
		render(K3sCreateClusterModal, { open: true, onCreate: vi.fn() });
		const blocked = await screen.findByRole<HTMLButtonElement>('button', { name: 'future-app' });
		await vi.waitFor(() => expect(blocked.textContent).toContain('최소 사양을 충족하는 선택 가능한 에이전트 플레이버가 없습니다.'));
		expect(blocked.disabled).toBe(true);
		expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Ray' }).disabled).toBe(false);
		expect(screen.queryByRole('button', { name: 'Slurm' })).toBeNull();
	});
	it('discards the draft on a project change or cancel', async () => {
		grant('drover-clusters_editor');
		withFlavors(matching);
		mocks.fetchWithAuth.mockImplementation(async () => Response.json([template]));
		const onCreate = vi.fn();
		const { container, rerender } = render(K3sCreateClusterModal, { open: true, projectId: 'first', onCreate });
		const selectTemplate = async () => {
			await vi.waitFor(() => expect((screen.getByRole('button', { name: 'future-app' }) as HTMLButtonElement).disabled).toBe(false));
			await fireEvent.click(screen.getByRole('button', { name: 'future-app' }));
			return screen.getByLabelText(/Private value/) as HTMLInputElement;
		};
		await fireEvent.input(await selectTemplate(), { target: { value: 'prior-project-draft' } });
		await rerender({ projectId: 'next' });
		const next = await selectTemplate();
		expect(next.value).toBe('');
		await fireEvent.input(next, { target: { value: 'cancelled-draft' } });
		await fireEvent.click(screen.getByRole('button', { name: '취소' }));
		await rerender({ open: true });
		expect((await selectTemplate()).value).toBe('');
		expect(onCreate).not.toHaveBeenCalled();
	});
});

it('uses a masked multiline PEM and warns explicitly when dind is selected', async () => {
	grant('drover-clusters_editor');
	const keyField = 'github_app_' + 'private_key';
	mocks.fetchWithAuth.mockResolvedValue(Response.json([{
		id: 'github-actions', title_key: 'applications.github_actions.title', version: '1.0.0',
		minimum: { servers: 1, agents: 0, server_cpu: 2, server_memory_mib: 2048, agent_cpu: 2, agent_memory_mib: 2048 },
		input_schema: { required: [keyField, 'container_mode'], properties: {
			[keyField]: { type: 'string', writeOnly: true }, container_mode: { type: 'string', enum: ['none', 'dind'] },
		} },
	}]));
	const onCreate = vi.fn();
	const { container } = render(K3sCreateClusterModal, { open: true, projectId: 'p', onCreate });
	await fireEvent.click(await screen.findByRole('button', { name: 'GitHub Actions 러너' }));
	await fireEvent.input(container.querySelector('[data-tour="drover-name"] input')!, { target: { value: 'runners' } });
	const textarea = screen.getByLabelText(/GitHub App 개인 키/) as HTMLTextAreaElement;
	expect(textarea.tagName).toBe('TEXTAREA');
	expect(textarea.classList.contains('masked')).toBe(true);
	expect(textarea.value).toBe('');
	expect(textarea.autocomplete).toBe('off');
	const mode = screen.getByLabelText(/컨테이너 모드/) as HTMLSelectElement;
	expect(mode.selectedOptions[0].textContent).toBe('none');
	await fireEvent.change(mode, { target: { value: '1' } });
	expect(screen.getByText(/dind는 특권 Docker 컨테이너/)).toBeTruthy();
	await fireEvent.input(textarea, { target: { value: 'line one\nline two' } });
	await fireEvent.click(container.querySelector('[data-tour="drover-create-submit"]')!);
	expect(onCreate.mock.calls[0][0].application_template.inputs).toEqual({ [keyField]: 'line one\nline two', container_mode: 'dind' });
});
