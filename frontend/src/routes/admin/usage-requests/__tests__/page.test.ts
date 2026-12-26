import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { writable } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { t } from '$lib/i18n/ns/usage-schedule';
import type { UsageExtensionPage, UsageExtensionRequest } from '$lib/types/instanceUsage';

const mocks = vi.hoisted(() => ({
	get: vi.fn(), post: vi.fn(), confirm: vi.fn(), success: vi.fn(), warning: vi.fn(), error: vi.fn(), desktop: true,
}));
vi.mock('$lib/api/client', () => ({ api: { get: mocks.get, post: mocks.post }, ApiError: class ApiError extends Error {
	constructor(public status: number, message: string) { super(message); }
} }));
vi.mock('$lib/stores/auth', () => ({ auth: writable(), authReady: writable(true), projectSwitching: writable(false) }));
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog: mocks.confirm }));
vi.mock('$lib/stores/toast', () => ({ toast: { success: mocks.success, warning: mocks.warning, error: mocks.error } }));
vi.mock('$lib/utils/tableBreakpoint', () => ({ tableDesktop: { get current() { return mocks.desktop; } } }));

import { ApiError } from '$lib/api/client';
import { auth } from '$lib/stores/auth';
import Page from '../+page.svelte';

const endpoint = '/api/v1/admin/usage-extension-requests';
const actor = {
	token: 'admin-token', accessExpiresAt: null, userId: 'admin', username: 'admin',
	projectId: null, projectName: null, availableProjects: [], roles: ['admin'], isSystemAdmin: true,
	canWrite: false, federated: false, domainId: 'operator-domain', domainName: null, identityDomainId: 'identity-domain',
	isDomainManager: false, sessionId: 'login-a',
};
const request: UsageExtensionRequest = {
	id: 'request-a', instance_id: 'vm-a', instance_name: 'Research VM', project_id: 'foreign-project', domain_id: 'foreign-domain',
	requested_by: 'researcher', requested_at: '2099-01-01T10:00:00Z', expires_at: '2099-04-15T10:00:00Z', reason: 'Finish training',
	schedule_revision: 'schedule-a', policy_revision: 'policy-a', revision: 'a'.repeat(32), approval: 'system', status: 'pending',
	reviewed_by: null, reviewed_at: null, can_review: true,
};
const empty: UsageExtensionPage = { items: [], next_cursor: null };
const first: UsageExtensionPage = { items: [request], next_cursor: null };

beforeEach(() => {
	vi.resetAllMocks();
	initLocale('en');
	auth.set(actor);
	mocks.desktop = true;
	mocks.get.mockResolvedValue(first);
	mocks.confirm.mockResolvedValue(true);
});
afterEach(cleanup);

describe('system usage approval queue', () => {
	it.each([true, false])('renders all request facts in the desktop table or compact card (desktop=%s)', async (desktop) => {
		mocks.desktop = desktop;
		const { container } = render(Page);
		await screen.findByText('Research VM');
		expect(mocks.get).toHaveBeenCalledExactlyOnceWith(`${endpoint}?status=pending`, 'admin-token', undefined,
			{ cache: 'no-store', signal: expect.any(AbortSignal) });
		const scope = within(desktop ? screen.getByRole('table') : screen.getByRole('article'));
		for (const value of ['vm-a', 'foreign-project', 'researcher', 'Finish training', t('request.pending'), t('admin.requestedAt'), t('requestedExpiry')]) {
			expect(scope.getByText(value)).toBeTruthy();
		}
		expect([...container.querySelectorAll('time')].map(element => element.dateTime)).toEqual([request.requested_at, request.expires_at]);
		expect(scope.getByRole('button', { name: t('approve') })).toBeTruthy();
	});

	it('loads the cursor, deduplicates results, and replaces the list when switching to all', async () => {
		const second = { ...request, id: 'request-b', instance_name: 'Second VM', can_review: false };
		const settled: UsageExtensionRequest = { ...request, status: 'approved', can_review: true };
		mocks.get.mockResolvedValueOnce({ ...first, next_cursor: 'cursor+1' })
			.mockResolvedValueOnce({ items: [request, second], next_cursor: null })
			.mockResolvedValueOnce({ items: [settled], next_cursor: null });
		render(Page);
		await fireEvent.click(await screen.findByRole('button', { name: t('loadMore') }));
		await screen.findByText('Second VM');
		expect(screen.getAllByRole('button', { name: t('approve') })).toHaveLength(1);
		expect(screen.getAllByText('Research VM')).toHaveLength(1);
		expect(mocks.get.mock.calls[1][0]).toBe(`${endpoint}?status=pending&cursor=cursor%2B1`);
		await fireEvent.click(screen.getByRole('button', { name: t('admin.all') }));
		await screen.findByText(t('request.approved'));
		expect(mocks.get.mock.calls[2][0]).toBe(`${endpoint}?status=all`);
		expect(screen.queryByText('Second VM')).toBeNull();
		expect(screen.queryByRole('button', { name: t('approve') })).toBeNull();
	});

	it.each(['approve', 'reject'] as const)('confirms %s before posting the exact revision and reloading', async decision => {
		const confirmation = Promise.withResolvers<boolean>();
		mocks.confirm.mockReturnValueOnce(confirmation.promise);
		mocks.get.mockResolvedValueOnce(first).mockResolvedValueOnce(empty);
		mocks.post.mockResolvedValue({ ...request, status: decision === 'approve' ? 'approved' : 'rejected' });
		render(Page);
		await fireEvent.click(await screen.findByRole('button', { name: t(decision) }));
		expect(mocks.confirm).toHaveBeenCalledWith(expect.stringContaining('Research VM'), expect.objectContaining({ confirmLabel: t(decision) }));
		expect(mocks.post).not.toHaveBeenCalled();
		auth.update(state => ({ ...state, token: 'rotated-token' }));
		confirmation.resolve(true);
		await screen.findByText(t('admin.emptyPending'));
		expect(mocks.post).toHaveBeenCalledExactlyOnceWith(`${endpoint}/request-a/review`, { decision, revision: request.revision },
			'rotated-token', undefined, { replayOnUnauthorized: false, signal: expect.any(AbortSignal) });
		expect(mocks.success).toHaveBeenCalledExactlyOnceWith(t('reviewSaved'));
		expect(mocks.get).toHaveBeenCalledTimes(2);
	});

	it('does not post when the reviewer cancels', async () => {
		mocks.confirm.mockResolvedValue(false);
		render(Page);
		await fireEvent.click(await screen.findByRole('button', { name: t('reject') }));
		expect(mocks.post).not.toHaveBeenCalled();
		expect(mocks.get).toHaveBeenCalledTimes(1);
	});

	it('notifies and refreshes the current list on conflict without replaying the review', async () => {
		mocks.get.mockResolvedValueOnce(first).mockResolvedValueOnce(empty);
		mocks.post.mockRejectedValueOnce(new ApiError(409, 'Changed request'));
		render(Page);
		await fireEvent.click(await screen.findByRole('button', { name: t('approve') }));
		await screen.findByText(t('admin.emptyPending'));
		expect(mocks.warning).toHaveBeenCalledExactlyOnceWith(t('admin.conflict'));
		expect(mocks.post).toHaveBeenCalledTimes(1);
		expect(mocks.success).not.toHaveBeenCalled();
	});

	it('reports a deleted instance as closed and refreshes instead of a generic error', async () => {
		mocks.get.mockResolvedValueOnce(first).mockResolvedValueOnce(empty);
		mocks.post.mockRejectedValueOnce(new ApiError(410, 'Instance no longer exists'));
		render(Page);
		await fireEvent.click(await screen.findByRole('button', { name: t('approve') }));
		await screen.findByText(t('admin.emptyPending'));
		expect(mocks.warning).toHaveBeenCalledExactlyOnceWith(t('requestInstanceDeleted'));
		expect(mocks.error).not.toHaveBeenCalled();
		expect(mocks.get).toHaveBeenCalledTimes(2);
		expect(mocks.post).toHaveBeenCalledTimes(1);
	});

	it('labels a request closed by instance deletion without review actions', async () => {
		const closed = { ...request, status: 'instance_deleted' as const, can_review: false };
		mocks.get.mockResolvedValueOnce(first).mockResolvedValueOnce({ items: [closed], next_cursor: null });
		render(Page);
		await screen.findByRole('button', { name: t('approve') });
		await fireEvent.click(screen.getByRole('button', { name: t('admin.all') }));
		await screen.findByText(t('request.instance_deleted'));
		expect(screen.queryByRole('button', { name: t('approve') })).toBeNull();
	});

	it('clears rows and does not submit a confirmation after administrator authority changes', async () => {
		const confirmation = Promise.withResolvers<boolean>();
		mocks.confirm.mockReturnValueOnce(confirmation.promise);
		render(Page);
		await fireEvent.click(await screen.findByRole('button', { name: t('approve') }));
		auth.update(state => ({ ...state, isSystemAdmin: false }));
		await waitFor(() => expect(screen.queryByText('Research VM')).toBeNull());
		confirmation.resolve(true);
		await tick();
		expect(mocks.post).not.toHaveBeenCalled();
		expect(mocks.get).toHaveBeenCalledTimes(1);
	});
});
