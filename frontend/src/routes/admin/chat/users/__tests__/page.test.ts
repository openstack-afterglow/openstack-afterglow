import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { t } from '$lib/i18n/ns/chat-studio';
import { t as settingsT } from '$lib/i18n/ns/chat-settings';

const mocks = vi.hoisted(() => {
	class ApiError extends Error {
		constructor(message: string, public status: number) {
			super(message);
		}
	}
	let authState = { token: 'browser-token', userId: 'user-1', projectId: 'project-1', isSystemAdmin: true };
	const authListeners = new Set<(value: typeof authState) => void>();
	const auth = {
		subscribe(run: (value: typeof authState) => void) {
			authListeners.add(run);
			run(authState);
			return () => authListeners.delete(run);
		},
		set(nextState: typeof authState) {
			authState = nextState;
			for (const run of authListeners) run(authState);
		}
	};
	return { get: vi.fn(), put: vi.fn(), delete: vi.fn(), confirm: vi.fn(), ApiError, auth };
});

vi.mock('$lib/stores/auth', () => ({ auth: mocks.auth }));
vi.mock('$lib/api/client', () => ({
	api: { get: mocks.get, put: mocks.put, delete: mocks.delete },
	ApiError: mocks.ApiError
}));
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog: mocks.confirm }));
vi.mock('$lib/stores/toast', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import UserStatsPage from '$lib/components/admin/chat/AdminChatUserStatsPage.svelte';

const volume = { prompt_tokens: 1200, completion_tokens: 300, total_tokens: 1500, request_count: 13, credited_cost: 42.5, raw_cost: 0.0425, domain_credited_cost: 0 };
const quota = {
	user_id: 'u1',
	project_id: null,
	monthly_credit_limit: '5000',
	weekly_credit_limit: null,
	configured_monthly_credit_limit: '5000',
	configured_weekly_credit_limit: null,
	monthly_limit_source: 'user',
	weekly_limit_source: 'default',
	weekly_bound_by_monthly: true,
	month_credited_cost: '12.5',
	week_credited_cost: '1',
	month_wallet_credited_cost: '12.5',
	month_domain_credited_cost: '0',
	week_wallet_credited_cost: '1',
	week_domain_credited_cost: '0',
	is_active: true,
	updated_at: null
};
const defaultQuota = {
	...quota,
	user_id: 'u2',
	monthly_credit_limit: '100000',
	configured_monthly_credit_limit: null,
	monthly_limit_source: 'default',
	month_credited_cost: '0',
	week_credited_cost: '0',
	month_wallet_credited_cost: '0',
	week_wallet_credited_cost: '0'
};
const alice = { user_id: 'u1', user_name: 'Alice', user_email: 'alice@example.test', user_domain_id: 'tenant-a', user_domain_name: 'Tenant A', user_enabled: true, identity_status: 'resolved', kind: 'user', domain_ids: ['tenant-a'], service_key: null, conversation_count: 4, last_used_at: null, quota, ...volume };
const bob = { ...alice, user_id: 'u2', user_name: 'Bob', user_email: 'bob@example.test', domain_ids: ['tenant-b'], conversation_count: 1, quota: defaultQuota, ...volume, prompt_tokens: 80, credited_cost: 3 };
const keyRow = {
	user_id: 'lumen:key:7', user_name: 'nightly batch', kind: 'service_key', domain_ids: ['tenant-a'], conversation_count: 0, last_used_at: null, quota: null,
	service_key: { api_key_id: 7, name: 'nightly batch', key_prefix: 'lmn_abc', owner_domain_id: 'tenant-a', is_active: true },
	...volume, prompt_tokens: 777, domain_credited_cost: 42.5
};
function response(overrides: Record<string, unknown> = {}) {
	return {
		period: 'month', since: '2026-12-01T00:00:00+00:00', domain_id: null, sort: 'cost', default_monthly_credit_limit: '100000',
		credit_policy: { credit_per_usd: '1000', usd_per_credit: '0.001', formula: '' },
		totals: { ...volume, request_count: 27, active_users: 3 }, items: [alice, bob, keyRow], has_more: false, ...overrides
	};
}
const usageDetail = {
	user_id: 'u1', range: '30d', period_start: '2026-11-12T00:00:00Z', period_end: '2026-12-11T00:00:00Z',
	overview: { prompt_tokens: 120, completion_tokens: 30, total_tokens: 150, credited_cost: '12.5', raw_cost: '0.0125', request_count: 2 },
	by_model: [{ model_name: 'gpt-5.4', provider: 'openai', prompt_tokens: 120, completion_tokens: 30, total_tokens: 150, credited_cost: '12.5', raw_cost: '0.0125', request_count: 2 }],
	by_source: [], records: [], next_before_id: null
};
const userPath = (query: string) => `/api/v1/chat/admin/stats/user-usage?${query}`;
const rowOf = async (name: string) => (await screen.findByText(name)).closest('tr') as HTMLElement;

describe('admin user statistics page', () => {
	beforeEach(() => {
		vi.clearAllMocks();
		mocks.auth.set({ token: 'browser-token', userId: 'user-1', projectId: 'project-1', isSystemAdmin: true });
		mocks.confirm.mockResolvedValue(true);
		mocks.get.mockImplementation((path: string) => {
			if (path === '/api/v1/admin/domains') return Promise.resolve({ items: [{ id: 'tenant-a', name: 'Tenant A', enabled: true }, { id: 'tenant-b', name: 'Tenant B', enabled: true }] });
			if (path.startsWith('/api/v1/chat/admin/stats/user-usage?')) return Promise.resolve(response());
			if (path.startsWith('/api/v1/chat/admin/stats/users/')) return Promise.resolve(usageDetail);
			return Promise.resolve({});
		});
		mocks.put.mockImplementation((path: string) =>
			Promise.resolve(path.endsWith('/defaults') ? { default_monthly_credit_limit: '80000' } : { ...defaultQuota, monthly_credit_limit: '3000', configured_monthly_credit_limit: '3000', monthly_limit_source: 'user', weekly_credit_limit: '700', configured_weekly_credit_limit: '700', weekly_limit_source: 'user' })
		);
		mocks.delete.mockResolvedValue({ ...quota, configured_monthly_credit_limit: null, monthly_credit_limit: '100000', monthly_limit_source: 'default' });
	});

	afterEach(cleanup);

	it('ranks users and service keys on open without choosing a domain', async () => {
		render(UserStatsPage);
		await rowOf('Alice (u1)');

		expect(mocks.get).toHaveBeenCalledWith(userPath('period=month&sort=cost&limit=25'), 'browser-token', 'project-1');
		const totals = screen.getByTestId('user-stats-totals');
		expect(within(totals).getByText('27')).toBeTruthy();
		const aliceRow = await rowOf('Alice (u1)');
		expect(within(aliceRow).getByText('1,500')).toBeTruthy();
		expect(within(aliceRow).getByText(t('adminUserStats.tokenSplit', { input: '1,200', output: '300' }))).toBeTruthy();
		expect(within(aliceRow).getByText('42.5')).toBeTruthy();
		expect(within(aliceRow).getByText(t('adminUserStats.conversationCount', { count: '4' }))).toBeTruthy();
		expect(within(aliceRow).getByText(t('adminUserStats.homeDomain', { domain: 'Tenant A' }))).toBeTruthy();
		const serviceRow = await rowOf('nightly batch');
		expect(await within(serviceRow).findByText(settingsT('apiKeys.createdDomain', { domain: 'Tenant A' }))).toBeTruthy();
	});

	it('identifies each person by name, email and home domain and flags unresolved identities', async () => {
		const ghost = { ...alice, user_id: 'ghost-id-0001', user_name: null, user_email: null, user_domain_id: null, user_domain_name: null, user_enabled: null, identity_status: 'not_found', domain_ids: [] };
		const flaky = { ...alice, user_id: 'flaky-id-0002', user_name: null, user_email: 'carol@example.test', user_enabled: false, identity_status: 'resolved', domain_ids: [] };
		const lost = { ...alice, user_id: 'lost-id-00003', user_name: null, user_email: null, user_domain_id: null, user_domain_name: null, user_enabled: null, identity_status: 'unavailable', domain_ids: [] };
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.startsWith('/api/v1/chat/admin/stats/user-usage?') ? response({ items: [alice, bob, ghost, flaky, lost] }) : { items: [] }));
		render(UserStatsPage);

		const aliceRow = await rowOf('Alice (u1)');
		expect(within(aliceRow).getByText('alice@example.test')).toBeTruthy();
		expect(within(aliceRow).getByText(t('adminUserStats.homeDomain', { domain: 'Tenant A' }))).toBeTruthy();
		// Usage in the home domain alone is not repeated as a second domain line.
		expect(within(aliceRow).queryByText(t('adminUserStats.usedIn', { domains: 'tenant-a' }))).toBeNull();
		const bobRow = await rowOf('Bob (u2)');
		expect(within(bobRow).getByText(t('adminUserStats.usedIn', { domains: 'tenant-b' }))).toBeTruthy();
		// The label falls back to the email, then to the id; a missing Keystone user is flagged, an unreachable lookup is not called missing.
		const emailOnly = await rowOf('carol@example.test (flaky-id)');
		expect(within(emailOnly).getByText(t('adminUserStats.accountDisabled'))).toBeTruthy();
		const missing = await rowOf('(ghost-id)');
		expect(within(missing).getByText(t('adminUserStats.identityMissing'))).toBeTruthy();
		const unavailable = await rowOf('(lost-id-)');
		expect(within(unavailable).getByText(t('adminUserStats.identityUnavailable'))).toBeTruthy();
		expect(within(unavailable).queryByText(t('adminUserStats.identityMissing'))).toBeNull();
	});

	it('tells personal API key use from web use and explains why no domain is listed', async () => {
		const john = { ...alice, user_id: 'john-id-0001', user_name: 'johnit96', user_email: 'john@example.test', domain_ids: [], user_domain_id: 'accounts', user_domain_name: 'Accounts', web_request_count: 2, api_request_count: 80008, request_count: 80010,
			api_keys: [{ api_key_id: 61, name: 'john_api', key_kind: 'personal', request_count: 80008 }] };
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.startsWith('/api/v1/chat/admin/stats/user-usage?') ? response({ items: [john, alice] }) : { items: [] }));
		render(UserStatsPage);

		const row = await rowOf('johnit96 (john-id-)');
		expect(within(row).getByText(t('adminUserStats.personalKey', { name: 'john_api', count: '80,008' }))).toBeTruthy();
		expect(within(row).getByText(t('adminUserStats.personalKeyNote'))).toBeTruthy();
		expect(within(row).getByText(t('adminUserStats.requestSplit', { web: '2', api: '80,008' }))).toBeTruthy();
		// A user with no API use shows neither the key lines nor the split.
		const web = await rowOf('Alice (u1)');
		expect(within(web).queryByText(t('adminUserStats.personalKeyNote'))).toBeNull();
		expect(web.textContent).not.toContain('API ');
	});

	it('shows a service key as one user row without personal quota actions', async () => {
		render(UserStatsPage);
		const row = await rowOf('nightly batch');

		expect(within(row).getByText(t('adminUserStats.serviceKey'))).toBeTruthy();
		expect(within(row).getByText('lmn_abc…')).toBeTruthy();
		expect(within(row).getByText(t('adminUserStats.tokenSplit', { input: '777', output: '300' }))).toBeTruthy();
		expect(within(row).getByText(t('adminUserStats.poolShare', { amount: '42.5' }))).toBeTruthy();
		expect(within(row).getByText(t('adminUserStats.serviceKeyQuota'))).toBeTruthy();
		expect(within(row).queryByRole('button', { name: t('adminUserStats.adjustQuota') })).toBeNull();
		expect(within(row).queryByRole('button', { name: t('adminQuotas.resetDefault') })).toBeNull();

		await fireEvent.click(within(row).getByRole('button', { name: t('adminQuotas.usage') }));
		await waitFor(() => expect(mocks.get).toHaveBeenCalledWith(expect.stringMatching(/^\/api\/v1\/chat\/admin\/stats\/users\/lumen%3Akey%3A7\?range=30d&limit=50/), 'browser-token', 'project-1'));
	});

	it('shows monthly use against the limit and weekly use against wallet-paid spend only', async () => {
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.startsWith('/api/v1/chat/admin/stats/user-usage?') ? response({
			items: [{ ...alice, quota: { ...quota, weekly_credit_limit: '1000', weekly_limit_source: 'user', month_credited_cost: '4200', week_credited_cost: '1500',
				month_wallet_credited_cost: '200', month_domain_credited_cost: '4000', week_wallet_credited_cost: '400', week_domain_credited_cost: '1100' } }, bob]
		}) : { items: [] }));
		render(UserStatsPage);
		const row = await rowOf('Alice (u1)');

		expect(within(row).getByRole('progressbar', { name: t('adminQuotas.monthlyUsage') }).getAttribute('aria-valuenow')).toBe('84');
		// 1,500 credits exceed the weekly limit in total, but only the 400 wallet-paid ones count against it.
		expect(row.textContent).toContain('(40%)');
		const other = await rowOf('Bob (u2)');
		expect(within(other).getByRole('progressbar', { name: t('adminQuotas.monthlyUsage') }).getAttribute('aria-valuenow')).toBe('0');
	});

	it('adjusts a default-limited user without losing the inherited monthly cap', async () => {
		render(UserStatsPage);
		const row = await rowOf('Bob (u2)');
		await fireEvent.click(within(row).getByRole('button', { name: t('adminUserStats.adjustQuota') }));
		expect((screen.getByLabelText(t('adminQuotas.personalMonthlyLabel')) as HTMLInputElement).value).toBe('100000');

		await fireEvent.input(screen.getByLabelText(t('adminQuotas.personalWeeklyLabel')), { target: { value: '700' } });
		await fireEvent.click(screen.getByRole('button', { name: t('adminQuotas.save') }));

		await waitFor(() => expect(mocks.put).toHaveBeenCalledWith('/api/v1/chat/admin/quotas/u2', { monthly_credit_limit: '100000', weekly_credit_limit: '700' }, 'browser-token', 'project-1'));
		// The saved limit replaces the row's quota without reloading the period volume.
		await waitFor(() => expect(within(screen.getByText('Bob (u2)').closest('tr') as HTMLElement).getByText('3,000')).toBeTruthy());
	});

	it('rejects a weekly limit above the monthly limit before sending', async () => {
		render(UserStatsPage);
		const row = await rowOf('Alice (u1)');
		await fireEvent.click(within(row).getByRole('button', { name: t('adminUserStats.adjustQuota') }));
		await fireEvent.input(screen.getByLabelText(t('adminQuotas.personalWeeklyLabel')), { target: { value: '9000' } });
		await fireEvent.click(screen.getByRole('button', { name: t('adminQuotas.save') }));

		expect(await screen.findByText(t('adminQuotas.weeklyExceedsMonthly'))).toBeTruthy();
		expect(mocks.put).not.toHaveBeenCalled();
	});

	it('updates the system default and resets a personal override', async () => {
		render(UserStatsPage);
		await rowOf('Alice (u1)');

		await fireEvent.input(screen.getByLabelText(t('adminQuotas.defaultMonthlyLabel')), { target: { value: '80000' } });
		await fireEvent.click(screen.getByRole('button', { name: t('adminQuotas.saveDefault') }));
		await waitFor(() => expect(mocks.put).toHaveBeenCalledWith('/api/v1/chat/admin/quotas/defaults', { monthly_credit_limit: '80000' }, 'browser-token', 'project-1'));

		await fireEvent.click(within(await rowOf('Alice (u1)')).getByRole('button', { name: t('adminQuotas.resetDefault') }));
		await waitFor(() => expect(mocks.delete).toHaveBeenCalledWith('/api/v1/chat/admin/quotas/u1', 'browser-token', 'project-1'));
	});

	it('does not submit a confirmed reset after the page unmounts', async () => {
		const confirmation = Promise.withResolvers<boolean>();
		mocks.confirm.mockReturnValue(confirmation.promise);
		const view = render(UserStatsPage);
		await fireEvent.click(within(await rowOf('Alice (u1)')).getByRole('button', { name: t('adminQuotas.resetDefault') }));
		view.unmount();
		confirmation.resolve(true);
		await confirmation.promise;
		expect(mocks.delete).not.toHaveBeenCalled();
	});

	it('refetches from the first row when the period, domain or sort changes', async () => {
		render(UserStatsPage);
		await rowOf('Alice (u1)');

		await fireEvent.click(screen.getByRole('button', { name: t('adminUserStats.period7d') }));
		await waitFor(() => expect(mocks.get).toHaveBeenCalledWith(userPath('period=7d&sort=cost&limit=25'), 'browser-token', 'project-1'));

		await fireEvent.change(screen.getByLabelText(t('adminUserStats.domainLabel')), { target: { value: 'tenant-a' } });
		await waitFor(() => expect(mocks.get).toHaveBeenCalledWith(userPath('period=7d&sort=cost&limit=25&domain_id=tenant-a'), 'browser-token', 'project-1'));

		await fireEvent.change(screen.getByLabelText(t('adminUserStats.sortLabel')), { target: { value: 'tokens' } });
		await waitFor(() => expect(mocks.get).toHaveBeenCalledWith(userPath('period=7d&sort=tokens&limit=25&domain_id=tenant-a'), 'browser-token', 'project-1'));
	});

	it('starts on the domain a domain statistics link points at', async () => {
		render(UserStatsPage, { initialDomainId: 'tenant-b' });
		await rowOf('Alice (u1)');

		expect(mocks.get).toHaveBeenCalledWith(userPath('period=month&sort=cost&limit=25&domain_id=tenant-b'), 'browser-token', 'project-1');
		expect((screen.getByLabelText(t('adminUserStats.domainLabel')) as HTMLSelectElement).value).toBe('tenant-b');
	});

	it('pages by offset and returns to the first page', async () => {
		mocks.get.mockImplementation((path: string) => {
			if (path === '/api/v1/admin/domains') return Promise.resolve({ items: [] });
			if (path.includes('offset=25')) return Promise.resolve(response({ items: [bob], has_more: false }));
			return Promise.resolve(response({ items: [alice], has_more: true }));
		});
		render(UserStatsPage);
		await rowOf('Alice (u1)');
		expect(screen.getByText(`${t('adminUserStats.rowsShown', { count: 1 })}`, { exact: false })).toBeTruthy();

		await fireEvent.click(screen.getByRole('button', { name: /다음|Next/ }));
		await rowOf('Bob (u2)');
		expect(screen.queryByText('Alice (u1)')).toBeNull();
		expect(mocks.get).toHaveBeenCalledWith(userPath('period=month&sort=cost&limit=25&offset=25'), 'browser-token', 'project-1');

		await fireEvent.click(screen.getByRole('button', { name: /이전|Previous/ }));
		await rowOf('Alice (u1)');
	});

	it('keeps the page across a token refresh but returns to the first page for another project', async () => {
		mocks.get.mockImplementation((path: string) => {
			if (path === '/api/v1/admin/domains') return Promise.resolve({ items: [] });
			if (path.includes('offset=25')) return Promise.resolve(response({ items: [bob], has_more: false }));
			return Promise.resolve(response({ items: [alice], has_more: true }));
		});
		render(UserStatsPage);
		await rowOf('Alice (u1)');
		await fireEvent.click(screen.getByRole('button', { name: /다음|Next/ }));
		await rowOf('Bob (u2)');

		mocks.auth.set({ token: 'refreshed-token', userId: 'user-1', projectId: 'project-1', isSystemAdmin: true });
		await waitFor(() => expect(mocks.get).toHaveBeenCalledWith(userPath('period=month&sort=cost&limit=25&offset=25'), 'refreshed-token', 'project-1'));
		await rowOf('Bob (u2)');

		mocks.auth.set({ token: 'project-two-token', userId: 'user-1', projectId: 'project-2', isSystemAdmin: true });
		await waitFor(() => expect(mocks.get).toHaveBeenCalledWith(userPath('period=month&sort=cost&limit=25'), 'project-two-token', 'project-2'));
		await rowOf('Alice (u1)');
	});

	it('reports a failed load instead of an empty list, even when the domain directory also fails', async () => {
		mocks.get.mockImplementation((path: string) => {
			if (path === '/api/v1/admin/domains') return Promise.reject(new mocks.ApiError('directory down', 500));
			return Promise.reject(new mocks.ApiError('lumen unavailable', 503));
		});
		render(UserStatsPage);

		expect(await screen.findByText('lumen unavailable')).toBeTruthy();
		expect(screen.queryByText('Alice (u1)')).toBeNull();
		expect(screen.queryByText(t('adminUserStats.empty'))).toBeNull();
	});

	it('opens timestamped per-user model usage detail', async () => {
		render(UserStatsPage);
		await fireEvent.click(within(await rowOf('Alice (u1)')).getByRole('button', { name: t('adminQuotas.usage') }));

		expect(await screen.findByRole('dialog')).toBeTruthy();
		expect((await screen.findAllByText('gpt-5.4')).length).toBeGreaterThanOrEqual(1);
		expect(mocks.get).toHaveBeenCalledWith(expect.stringMatching(/^\/api\/v1\/chat\/admin\/stats\/users\/u1\?range=30d&limit=50/), 'browser-token', 'project-1');
	});
});
