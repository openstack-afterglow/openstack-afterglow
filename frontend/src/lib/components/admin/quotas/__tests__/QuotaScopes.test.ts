import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/client';
import { auth, authReady, projectSwitching, logoutInProgress } from '$lib/stores/auth';
import { confirmDialog } from '$lib/stores/confirm.svelte';
import { t } from '$lib/i18n/ns/admin-identity';
import { t as tw } from '$lib/i18n/ns/workspace-iam';
import { t as tp } from '$lib/i18n/ns/compute-pools';
import { t as gpuT } from '$lib/i18n/ns/gpu-quota-requests';
import { t as tn } from '$lib/i18n/ns/nav';
import AdminQuotasPage from '../AdminQuotasPage.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), goto: vi.fn(), names: vi.fn() }));
vi.mock('$lib/api/client', () => ({
	api: { get: mocks.get, post: mocks.post, put: mocks.put, delete: vi.fn() },
	ApiError: class ApiError extends Error { constructor(public status: number, message: string) { super(message); } },
}));
vi.mock('$app/navigation', () => ({ goto: mocks.goto }));
vi.mock('$lib/stores/projectNames', () => ({ projectNames: { loadMetadata: mocks.names } }));
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog: vi.fn() }));
const originalAuth = get(auth);

const budgets = (domain: string, extra = {}) => ({ domain_id: domain, revision: 4, ceilings: {}, defaults: {}, enforcement_scope: 'afterglow_project_allocations', defaults_future_only: true, drift: false, allocations: {}, projects: [], operations: [], allocation_blocked: false, blocking_operation_id: null, ...extra });
const domainRow = (id: string, extra = {}) => ({ id, name: id === 'd-a' ? 'Domain A' : 'Domain B', kind: 'organization', managed: true, project_count: 1, limits: { cores: 100 }, unsettled: false, allocated: { instances: 10, cores: 64, ram: -1, gigabytes: null }, in_use: { instances: 3, cores: 9, ram: 2048, gigabytes: null }, unread_projects: 0, state: 'ready', ...extra });
const summary = (items = [domainRow('d-a'), domainRow('d-b', { limits: {} })], extra = {}) => ({ items, complete: true, limits_available: true, pending: 0, ...extra });
const projectPage = { domain_id: 'd-a', total: 1, complete: true, offset: 0, items: [{ id: 'p-a', name: 'Alpha', enabled: true, quotas: { cores: { limit: 8, in_use: 6 }, instances: null } }] };
const request = { id: '11111111111111111111111111111111', domain_id: 'd-b', project_id: 'p-b', requester_id: 'manager', gpu_profile_name: 'approved-gpu', resource_class: 'CUSTOM_PCI_10DE_2684', additional: 2, baseline_limit: 1, target_limit: 3, pool_revision: 2, reason: '', status: 'pending', created_at: '2026-10-31T00:00:00Z', reviewer_id: null, reviewed_at: null, note: '' };

let queue: { items: unknown[]; next_cursor: string | null };
let projectQuota: Record<string, unknown>;
let queueDomainKind: 'personal' | 'account' | 'organization' | 'legacy' | undefined;
let rows: ReturnType<typeof summary>;

function answer(path: string) {
	if (path.startsWith('/api/v1/admin/gpu-quota-requests?')) return Promise.resolve(queue);
	if (path.startsWith('/api/v1/admin/domain-quotas/d-a/projects')) return Promise.resolve(projectPage);
	if (path.startsWith('/api/v1/admin/domain-quotas')) return Promise.resolve(rows);
	if (path === '/api/v1/admin/domains') return Promise.resolve({ items: [{ id: 'd-a', name: 'Domain A', enabled: true }, { id: 'd-b', name: 'Domain B', enabled: true, kind: queueDomainKind }] });
	if (path === '/api/v1/admin/domains/d-a/quotas') return Promise.resolve(budgets('d-a', { ceilings: { cores: 100 } }));
	if (path.endsWith('/compute-pool')) return Promise.resolve({ domain_id: path.split('/')[5], state: 'unmanaged', revision: 0, enabled: false, limits: {}, project_limits: {}, usage: {}, available: {}, projects: [], policy_ready: false, control_scope: 'afterglow', gpu_profiles: [] });
	if (path === '/api/v1/admin/quotas/p-a') return Promise.resolve(projectQuota);
	throw new Error(`Unexpected path: ${path}`);
}

describe('system administrator quota page', () => {
	beforeEach(() => {
		vi.resetAllMocks();
		projectSwitching.set(false); logoutInProgress.set(false);
		auth.set({ ...originalAuth, token: 'token', userId: 'admin', projectId: 'admin-project', domainId: 'admin-domain', identityDomainId: 'admin-domain', isSystemAdmin: true, sessionId: 'quota-session' });
		authReady.set(true);
		queue = { items: [], next_cursor: null };
		queueDomainKind = 'organization';
		rows = summary();
		projectQuota = { compute: { cores: { limit: 8, in_use: 6 }, ram: { limit: 16384, in_use: 2048 } }, volume: null, network: null, file_storage: null };
		mocks.names.mockResolvedValue({ failed: false, projects: [{ id: 'p-a', name: 'Alpha', domain_id: 'd-a' }, { id: 'p-b', name: 'Beta', domain_id: 'd-b' }] });
		mocks.get.mockImplementation(answer);
		mocks.post.mockResolvedValue({ operations: [], errors: [] });
		vi.mocked(confirmDialog).mockResolvedValue(true);
	});

	it('lists every domain with its limit, the allocated sum and use, and links to the domain', async () => {
		render(AdminQuotasPage);
		const link = await screen.findByRole('link', { name: 'Domain A' });
		expect(link.getAttribute('href')).toBe('/admin/quotas?domain=d-a');
		const row = link.closest('tr, article, li, [data-testid]') as HTMLElement;
		expect(within(row).getAllByText(t('quotaPage.domainLimit')).length).toBeGreaterThan(0);
		expect(row.textContent).toContain(tw('unlimited'));
		expect(row.textContent).toContain(t('quotaPage.unknown'));
		expect(screen.queryByRole('heading', { name: gpuT('queueTitle') })).toBeNull();
		expect(mocks.put).not.toHaveBeenCalled();
	});

	it.each(['personal', 'account'])('does not link to quota editing for a %s domain', async (kind) => {
		rows = summary([domainRow('d-a', { name: 'Renamed space', kind, managed: false }), domainRow('d-b', { name: 'Personal' })]);
		render(AdminQuotasPage);
		await screen.findByText('Renamed space');
		expect(screen.queryByRole('link', { name: 'Renamed space' })).toBeNull();
		expect(screen.getByRole('link', { name: 'Personal' }).getAttribute('href')).toBe('/admin/quotas?domain=d-b');
	});

	it.each([['personal', 'p-a'], ['personal', ''], ['account', 'p-a'], ['account', '']])(
		'explains why %s domain quota management at a direct URL is unavailable (project=%s)', async (kind, project) => {
			rows = summary([domainRow('d-a', { kind, managed: false })]);
			render(AdminQuotasPage, { domain: 'd-a', project });
			await screen.findByText(tn('spaceUnavailable.title'));
			expect(mocks.get.mock.calls.some(([path]) => path === '/api/v1/admin/quotas/p-a' || path === '/api/v1/admin/domains/d-a/quotas')).toBe(false);
			expect(mocks.get.mock.calls.some(([path]) => path.startsWith('/api/v1/admin/domain-quotas/d-a/projects'))).toBe(false);
			expect(mocks.names).not.toHaveBeenCalled();
		},
	);

	it('shows unread stored limits as unknown, never as unlimited or not set', async () => {
		rows = summary([domainRow('d-a', { limits: null, allocated: null, in_use: null, state: 'unavailable' })], { limits_available: false });
		render(AdminQuotasPage);
		await screen.findByText(t('quotaPage.limitsUnavailable'));
		expect(screen.getByText(t('quotaPage.totalsUnavailable'))).toBeTruthy();
		expect(screen.queryByText(t('quotaPage.noLimit'))).toBeNull();
		expect(screen.queryByText(tw('unlimited'))).toBeNull();
	});

	it('shows the number of open GPU requests on their tab and keeps the queue there', async () => {
		queue = { items: [request], next_cursor: 'more' };
		const view = render(AdminQuotasPage);
		const tab = await screen.findByRole('tab', { name: t('quotaPage.tabGpuCount', { count: '1+' }) });
		await fireEvent.click(tab);
		expect(mocks.goto).toHaveBeenCalledWith('/admin/quotas?tab=gpu', { keepFocus: true, noScroll: true });
		await view.rerender({ tab: 'gpu' });
		await screen.findByRole('heading', { name: gpuT('queueTitle') });
		await screen.findByText('approved-gpu');
		expect(screen.queryByRole('region', { name: tp('title') })).toBeNull();
		await fireEvent.click(await screen.findByRole('button', { name: gpuT('openDomain') }));
		await waitFor(() => expect(mocks.get).toHaveBeenCalledWith('/api/v1/admin/domains/d-b/compute-pool', 'token', 'admin-project', { cache: 'no-store' }));
		expect(screen.getByRole('link', { name: tp('managePools') }).getAttribute('href')).toBe('/admin/domains/d-b?tab=compute');
		expect(mocks.put).not.toHaveBeenCalled();
		expect(mocks.post).not.toHaveBeenCalled();
	});

	it.each(['personal', 'account', undefined] as const)('keeps rejection but not approval or management for an old %s request', async (kind) => {
		queueDomainKind = kind;
		queue = { items: [request], next_cursor: null };
		render(AdminQuotasPage, { tab: 'gpu' });
		await screen.findByRole('button', { name: gpuT('reject') });
		await waitFor(() => expect(mocks.get.mock.calls.some(([path]) => path === '/api/v1/admin/domains')).toBe(true));
		expect(screen.queryByRole('button', { name: gpuT('fulfill') })).toBeNull();
		expect(screen.queryByRole('button', { name: gpuT('openDomain') })).toBeNull();
	});

	it('shows a domain limit and the projects of the domain with an edit link each', async () => {
		render(AdminQuotasPage, { domain: 'd-a' });
		const edit = await screen.findByRole('link', { name: t('quotaPage.editQuotaFor', { name: 'Alpha' }) });
		expect(edit.getAttribute('href')).toBe('/admin/quotas?domain=d-a&project=p-a');
		expect((await screen.findByLabelText(tw('field.cores')) as HTMLInputElement).value).toBe('100');
		expect(screen.queryByTestId('quota-compute-cores')).toBeNull();
	});

	it('refuses to edit a project that belongs to another domain', async () => {
		render(AdminQuotasPage, { domain: 'd-a', project: 'p-b' });
		await screen.findByText(t('quotaPage.projectDomainMismatch'));
		expect(mocks.get.mock.calls.some(([path]) => path === '/api/v1/admin/quotas/p-b')).toBe(false);
	});

	it('edits one project, naming the limits that were shown', async () => {
		mocks.put.mockImplementation(async () => { projectQuota = { ...projectQuota, compute: { cores: { limit: 12, in_use: 6 }, ram: { limit: 16384, in_use: 2048 } } }; return { status: 'updated', updated: ['compute'], errors: {} }; });
		render(AdminQuotasPage, { domain: 'd-a', project: 'p-a' });
		await fireEvent.input(await screen.findByTestId('quota-compute-cores'), { target: { value: '12' } });
		await fireEvent.click(screen.getByTestId('save-compute-btn'));
		await waitFor(() => expect(mocks.put).toHaveBeenCalledExactlyOnceWith('/api/v1/admin/quotas/p-a', { cores: 12, expected: { cores: 8 } }, 'token', 'admin-project'));
		expect(confirmDialog).not.toHaveBeenCalled();
	});

	it('asks before saving a limit below current use and writes nothing when declined', async () => {
		vi.mocked(confirmDialog).mockResolvedValue(false);
		render(AdminQuotasPage, { domain: 'd-a', project: 'p-a' });
		await fireEvent.input(await screen.findByTestId('quota-compute-cores'), { target: { value: '2' } });
		await fireEvent.click(screen.getByTestId('save-compute-btn'));
		await waitFor(() => expect(confirmDialog).toHaveBeenCalledOnce());
		expect(mocks.put).not.toHaveBeenCalled();
	});

	it('reports a change by someone else, reads the current limits again and keeps the typed value', async () => {
		mocks.put.mockImplementation(async () => {
			projectQuota = { ...projectQuota, compute: { cores: { limit: 9, in_use: 6 }, ram: { limit: 16384, in_use: 2048 } } };
			throw new ApiError(409, 'quota_changed_elsewhere:cores');
		});
		render(AdminQuotasPage, { domain: 'd-a', project: 'p-a' });
		const cores = await screen.findByTestId('quota-compute-cores') as HTMLInputElement;
		await fireEvent.input(cores, { target: { value: '12' } });
		await fireEvent.click(screen.getByTestId('save-compute-btn'));
		await screen.findByText(tw('problem.quota_changed_elsewhere', { field: tw('field.cores') }));
		await waitFor(() => expect(mocks.get.mock.calls.filter(([path]) => path === '/api/v1/admin/quotas/p-a')).toHaveLength(2));
		expect(cores.value).toBe('12');
	});

	it.each([
		['quota_budget_exceeded:port', () => t('quotaController.budgetExceeded', { field: 'port' })],
		['Another role change is in progress', () => t('quotaController.graphBusy')],
	] as const)('shows the localized reason when a quota save returns 409 %s', async (detail, expected) => {
		projectQuota = { compute: null, volume: null, file_storage: null, network: { port: { limit: 10, in_use: 0 } } };
		mocks.put.mockRejectedValue(new ApiError(409, detail));
		render(AdminQuotasPage, { domain: 'd-a', project: 'p-a' });
		await fireEvent.input(await screen.findByTestId('quota-network-port'), { target: { value: '11' } });
		await fireEvent.click(screen.getByTestId('save-network-btn'));
		await screen.findByText(expected());
		expect(screen.queryByText(t('quotaForm.saveFailed'))).toBeNull();
	});

	it('reads nothing without a system administrator session', async () => {
		auth.set({ ...get(auth), isSystemAdmin: false });
		render(AdminQuotasPage, { domain: 'd-a' });
		await Promise.resolve();
		expect(mocks.get).not.toHaveBeenCalled();
	});
});
