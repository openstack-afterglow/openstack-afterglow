import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { auth, authReady, projectSwitching, logoutInProgress } from '$lib/stores/auth';
import type { DomainBudgets } from '$lib/api/workspaceIam';
import { t } from '$lib/i18n/ns/workspace-iam';
import { t as td } from '$lib/i18n/ns/domain-admin';
import { page } from '$app/state';
import { goto } from '$app/navigation';
import { confirmDialog } from '$lib/stores/confirm.svelte';
const mocks = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), post: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: mocks, ApiError: class ApiError extends Error {} }));
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog: vi.fn() }));
vi.mock('$app/state', () => ({ page: { params: { id: 'domain-a' }, url: new URL('http://localhost/admin/domains/domain-a') } }));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
import DomainBudgetEditor from './DomainBudgetEditor.svelte';
import DomainPage from '../../../../routes/admin/domains/[id]/+page.svelte';
const originalAuth = get(auth), originalReady = get(authReady), originalSwitching = get(projectSwitching), originalLogout = get(logoutInProgress);
const ceilings = { instances: 3, cores: 8, ram: 16384 };
const budgets: DomainBudgets = { domain_id: 'domain-a', revision: 1, ceilings, defaults: {}, enforcement_scope: 'afterglow_project_allocations', defaults_future_only: true, drift: false, allocations: {}, projects: [], operations: [], allocation_blocked: false, blocking_operation_id: null };
beforeEach(() => { vi.resetAllMocks(); auth.set({ ...originalAuth, token: 'token', sessionId: 'session-a', userId: 'admin', projectId: 'admin-project', isSystemAdmin: true }); authReady.set(true); projectSwitching.set(false); logoutInProgress.set(false); mocks.get.mockResolvedValue(budgets); mocks.put.mockResolvedValue({ ...budgets, revision: 2 }); });
afterEach(() => { cleanup(); auth.set(originalAuth); authReady.set(originalReady); projectSwitching.set(originalSwitching); logoutInProgress.set(originalLogout); });
function openRoute(query: string) {
	Object.assign(page, { url: new URL(`http://localhost/admin/domains/domain-a?domain_id=domain-a${query}`) });
	mocks.get.mockImplementation((path: string) => {
		if (path === '/api/v1/admin/domains') return Promise.resolve({ items: [{ id: 'domain-a', name: 'Domain A', enabled: true }] });
		if (path.endsWith('/quotas')) return Promise.resolve(budgets);
		return Promise.reject(new Error('unexpected request'));
	});
	render(DomainPage);
}
it('opens overview without panel requests and preserves domain context on tab navigation', async () => {
	openRoute('');
	const tab = await screen.findByRole('tab', { name: td('tabs.compute') });
	expect(mocks.get.mock.calls.map(([path]) => path)).toEqual(['/api/v1/admin/domains']);
	await fireEvent.click(tab);
	expect(goto).toHaveBeenCalledWith(new URL(`${page.url}&tab=compute`), { keepFocus: true, noScroll: true });
});
it('opens the observation panel for legacy section bookmarks without fetching other panels', async () => {
	openRoute('#domain-resource-observations');
	const tab = await screen.findByRole('tab', { name: td('tabs.observation'), selected: true });
	expect(screen.getByRole('tabpanel').id).toBe(tab.getAttribute('aria-controls'));
	expect(mocks.get.mock.calls.map(([path]) => path)).toEqual(['/api/v1/admin/domains', '/api/v1/admin/domains/domain-a/monitoring?window=24h']);
	await fireEvent.click(screen.getByRole('tab', { name: td('tabs.compute') }));
	expect(goto).toHaveBeenCalledWith(new URL('http://localhost/admin/domains/domain-a?domain_id=domain-a&tab=compute'), { keepFocus: true, noScroll: true });
});
it('opens a budget deep link and saves native CPU/RAM ceilings without loading pool policy', async () => {
	openRoute('&tab=budget');
	const cores = await screen.findByLabelText(t('field.cores')) as HTMLInputElement;
	expect(cores.value).toBe('8');
	expect((screen.getByLabelText(t('field.ram')) as HTMLInputElement).value).toBe('16384');
	expect(mocks.get.mock.calls.map(([path]) => path)).toEqual(['/api/v1/admin/domains', '/api/v1/admin/domains/domain-a/quotas']);
	await fireEvent.input(cores, { target: { value: '12' } });
	await fireEvent.input(screen.getByLabelText(t('field.ram')), { target: { value: '24576' } });
	await fireEvent.click(screen.getByRole('button', { name: t('save') }));
	await waitFor(() => expect(mocks.put).toHaveBeenCalledExactlyOnceWith('/api/v1/admin/domains/domain-a/quotas', { revision: 1, ceilings: { instances: 3, cores: 12, ram: 24576 } }, 'token', 'admin-project', { replayOnUnauthorized: false, beforeDispatch: expect.any(Function) }));
	await screen.findByText(t('reloadRequired'));
	expect(screen.queryByRole('button', { name: t('save') })).toBeNull();
});
it('keeps unknown native operations blocked without pool authority', async () => {
	mocks.get.mockResolvedValue({ ...budgets, allocation_blocked: true, blocking_operation_id: 'unknown-native' });
	render(DomainBudgetEditor, { domainId: 'domain-a' });
	const save = await screen.findByRole('button', { name: t('save') });
	expect((save as HTMLButtonElement).disabled).toBe(true);
	await fireEvent.click(save);
	expect(mocks.put).not.toHaveBeenCalled();
});
it('rejects a native allocation snapshot for a different domain', async () => {
	mocks.get.mockResolvedValue({ ...budgets, domain_id: 'other-domain' });
	render(DomainBudgetEditor, { domainId: 'domain-a' });
	await screen.findByText(t('loadFailed'));
	expect(screen.queryByRole('button', { name: t('save') })).toBeNull();
	expect(mocks.put).not.toHaveBeenCalled();
});
it('requires a fresh native snapshot after losing administrator authority', async () => {
	const view = render(DomainBudgetEditor, { domainId: 'domain-a' });
	await screen.findByRole('button', { name: t('save') });
	auth.update(state => ({ ...state, isSystemAdmin: false }));
	await view.rerender({ domainId: 'domain-a' });
	await screen.findByText(t('denied'));
	expect(screen.queryByRole('button', { name: t('save') })).toBeNull();
	expect(mocks.put).not.toHaveBeenCalled();
});
const allocated: DomainBudgets = { ...budgets, ceilings: { backups: 30, gigabytes: 100 }, allocations: { backups: { limit: 20, status: 'ready', within_budget: true }, gigabytes: { limit: -1, status: 'unlimited', within_budget: false } } };
it.each([false, true])('saves a limit below the current allocation only after confirmation (%s)', async accepted => {
	mocks.get.mockResolvedValue(allocated);
	vi.mocked(confirmDialog).mockResolvedValue(accepted);
	render(DomainBudgetEditor, { domainId: 'domain-a' });
	await fireEvent.input(await screen.findByLabelText(t('field.backups')), { target: { value: '10' } });
	await fireEvent.click(screen.getByRole('button', { name: t('save') }));
	await waitFor(() => expect(confirmDialog).toHaveBeenCalledExactlyOnceWith(t('confirmLower', { fields: t('field.backups') }), { confirmLabel: t('confirmLowerAction') }));
	if (!accepted) { await Promise.resolve(); expect(mocks.put).not.toHaveBeenCalled(); return; }
	await waitFor(() => expect(mocks.put.mock.calls[0]?.[1]).toEqual({ revision: 1, ceilings: { backups: 10, gigabytes: 100 }, confirm_over_allocation: true }));
});
it('names a cleared backup limit so that the server does not keep it', async () => {
	mocks.get.mockResolvedValue(allocated);
	render(DomainBudgetEditor, { domainId: 'domain-a' });
	await fireEvent.input(await screen.findByLabelText(t('field.backups')), { target: { value: '' } });
	await fireEvent.click(screen.getByRole('button', { name: t('save') }));
	await waitFor(() => expect(mocks.put.mock.calls[0]?.[1]).toEqual({ revision: 1, ceilings: { gigabytes: 100 }, cleared: ['backups'] }));
	expect(confirmDialog).not.toHaveBeenCalled();
});
it('repeats a partly refused operation and lists the services that are still open', async () => {
	mocks.get.mockResolvedValue({ ...budgets, operations: [{ id: 'op-1', project_id: 'project-a', status: 'partial', requested: { backups: 5 }, created_at: '2026-12-26T00:00:00Z', sections: { volume: { status: 'failed', error: 'native_request_refused' } }, retryable: true, retry_after_seconds: 0 }] });
	mocks.post.mockResolvedValue({ domain_id: 'domain-a', project_id: 'project-a', operation_id: 'op-2', status: 'partial', updated: [], errors: { volume: 'native_request_refused' } });
	render(DomainBudgetEditor, { domainId: 'domain-a' });
	await fireEvent.click(await screen.findByRole('button', { name: t('retry'), hidden: true }));
	await waitFor(() => expect(mocks.post.mock.calls[0]?.[0]).toBe('/api/v1/admin/domains/domain-a/quotas/operations/op-1/retry'));
	await screen.findByText(t('partialOutcome'));
	expect(screen.getByText(`${t('service.volume')}: ${t('problem.native_request_refused', { field: '' })}`)).toBeTruthy();
});
