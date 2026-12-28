import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DomainBudgets } from '$lib/api/workspaceIam';

const { api } = vi.hoisted(() => ({ api: { get: vi.fn(), put: vi.fn() } }));
vi.mock('$lib/api/client', () => ({ api, ApiError: class ApiError extends Error { constructor(public status: number, message: string) { super(message); } } }));
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'token', userId: 'actor', domainId: 'domain-a', isDomainManager: true }),
	authReady: writable(true), projectSwitching: writable(false), logoutInProgress: writable(false)
}));
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog: vi.fn() }));
import { confirmDialog } from '$lib/stores/confirm.svelte';
import { t } from '$lib/i18n/ns/workspace-iam';
import { t as iam } from '$lib/i18n/ns/domain-iam';
import DomainIamConsole from '../DomainIamConsole.svelte';

const budgets: DomainBudgets = { domain_id: 'domain-a', revision: 1, ceilings: {}, defaults: {}, enforcement_scope: 'afterglow_project_allocations', defaults_future_only: true, drift: false, allocations: {}, projects: [{ id: 'project-a', name: 'Project A', enabled: true }, { id: 'project-b', name: 'Project B', enabled: true }], operations: [], allocation_blocked: false, blocking_operation_id: null };
const quota = (id: string) => ({ project_id: id, compute: { cores: { limit: 8, in_use: 6 } }, volume: null, network: null, file_storage: null, availability: { compute: true }, errors: {} });
function answer(path: string) {
	if (path.endsWith('/compute-pool')) return { domain_id: 'domain-a', state: 'unmanaged', revision: 0, enabled: false, limits: {}, project_limits: {}, usage: {}, available: {}, projects: [], policy_ready: false, control_scope: 'afterglow', gpu_profiles: [] };
	if (path.endsWith('/context')) return { domain_id: 'domain-a', domain_name: 'Domain A', is_domain_manager: true };
	const project = path.match(/\/projects\/([^/]+)\/quotas$/)?.[1];
	if (project) return quota(project);
	if (path.endsWith('/quotas')) return budgets;
	throw new Error(`Unexpected path: ${path}`);
}
beforeEach(() => {
	vi.resetAllMocks();
	api.get.mockImplementation((path: string) => Promise.resolve(answer(path)));
});
afterEach(cleanup);

describe('domain manager project quota page', () => {
	it('opens the editor of the linked project and saves with the shown limit', async () => {
		api.put.mockResolvedValue({ domain_id: 'domain-a', project_id: 'project-b', operation_id: 'op', status: 'updated', updated: ['compute'], errors: {} });
		render(DomainIamConsole, { view: 'quotas', project: 'project-b' });
		expect(await screen.findByRole('heading', { name: iam('quotasTitle') })).toBeTruthy();
		const cores = await screen.findByLabelText(t('field.cores')) as HTMLInputElement;
		expect(cores.value).toBe('8');
		expect(screen.queryByRole('button', { name: iam('users') })).toBeNull();
		await fireEvent.input(cores, { target: { value: '12' } });
		await fireEvent.click(screen.getByRole('button', { name: t('save') }));
		await waitFor(() => expect(api.put).toHaveBeenCalledOnce());
		expect(api.put.mock.calls[0].slice(0, 2)).toEqual(['/api/v1/iam/projects/project-b/quotas', { cores: 12, expected: { cores: 8 } }]);
	});

	it('asks before a limit below current use and writes nothing when declined', async () => {
		vi.mocked(confirmDialog).mockResolvedValue(false);
		render(DomainIamConsole, { view: 'quotas', project: 'project-a' });
		await fireEvent.input(await screen.findByLabelText(t('field.cores')), { target: { value: '2' } });
		await fireEvent.click(screen.getByRole('button', { name: t('save') }));
		await waitFor(() => expect(confirmDialog).toHaveBeenCalledOnce());
		expect(api.put).not.toHaveBeenCalled();
	});

	it('reports a linked project of another domain instead of editing a different one', async () => {
		render(DomainIamConsole, { view: 'quotas', project: 'foreign' });
		await screen.findByText(iam('quotaProjectMissing'));
		expect(screen.queryByLabelText(t('field.cores'))).toBeNull();
		expect(api.get.mock.calls.some(([path]) => path.includes('/projects/'))).toBe(false);
	});
});
