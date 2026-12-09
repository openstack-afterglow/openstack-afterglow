import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { t } from '$lib/i18n/ns/chat-studio';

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

import QuotaPage from '$lib/components/admin/chat/AdminChatQuotasPage.svelte';

const users = {
	items: [
		{ id: 'u1', name: 'alice', email: 'a@x', enabled: true, domain_id: 'tenant-a' },
		{ id: 'u2', name: 'bob', email: 'b@x', enabled: true, domain_id: 'tenant-a' }
	],
	next_marker: null
};
const quota = {
	user_id: 'u1',
	project_id: null,
	monthly_credit_limit: '5000',
	weekly_credit_limit: null,
	configured_monthly_credit_limit: '5000',
	configured_weekly_credit_limit: null,
	monthly_limit_source: 'user',
	weekly_limit_source: 'user',
	weekly_bound_by_monthly: true,
	month_credited_cost: '12.5',
	week_credited_cost: '1',
	is_active: true,
	updated_at: null
};
const quotaList = {
	default_monthly_credit_limit: '100000',
	default_weekly_credit_limit: null,
	credit_policy: {
		credit_per_usd: '1000',
		usd_per_credit: '0.0010000000',
		formula: 'credited_cost = raw_cost × margin × credit_per_usd'
	},
	items: [quota]
};
const usageDetail = {
	user_id: 'u1',
	range: '30d',
	period_start: '2026-08-12T00:00:00Z',
	period_end: '2026-09-11T00:00:00Z',
	overview: {
		prompt_tokens: 120,
		completion_tokens: 30,
		total_tokens: 150,
		credited_cost: '12.5',
		raw_cost: '0.0125',
		request_count: 2
	},
	by_model: [
		{
			model_name: 'gpt-5.4',
			provider: 'openai',
			prompt_tokens: 120,
			completion_tokens: 30,
			total_tokens: 150,
			credited_cost: '12.5',
			raw_cost: '0.0125',
			request_count: 2
		}
	],
	by_source: [
		{
			source: 'api',
			prompt_tokens: 120,
			completion_tokens: 30,
			total_tokens: 150,
			credited_cost: '12.5',
			raw_cost: '0.0125',
			request_count: 2
		}
	],
	records: [
		{
			id: 9,
			created_at: '2026-09-10T03:04:05Z',
			model_name: 'gpt-5.4',
			provider: 'openai',
			prompt_tokens: 100,
			completion_tokens: 20,
			total_tokens: 120,
			credited_cost: '10',
			raw_cost: '0.01',
			source: 'api',
			api_key_id: 3,
			pricing_status: 'priced'
		}
	],
	next_before_id: null
};

describe('admin user quota page', () => {
	beforeEach(() => {
		vi.clearAllMocks();
		mocks.auth.set({ token: 'browser-token', userId: 'user-1', projectId: 'project-1', isSystemAdmin: true });
		mocks.confirm.mockResolvedValue(true);
		mocks.get.mockImplementation((path: string) => {
			if (path.startsWith('/api/v1/admin/users?')) return Promise.resolve(users);
			if (path === '/api/v1/chat/admin/quotas') return Promise.resolve(quotaList);
			if (path.startsWith('/api/v1/chat/admin/stats/users/u1?')) return Promise.resolve(usageDetail);
			return Promise.resolve({});
		});
		mocks.put.mockImplementation((path: string) => {
			if (path === '/api/v1/chat/admin/quotas/defaults') {
				return Promise.resolve({ default_monthly_credit_limit: '80000' });
			}
			return Promise.resolve({
				...quota,
				user_id: 'u2',
				monthly_credit_limit: '3000',
				weekly_credit_limit: '700',
				configured_monthly_credit_limit: '3000',
				configured_weekly_credit_limit: '700',
				month_credited_cost: '0',
				week_credited_cost: '0'
			});
		});
		mocks.delete.mockResolvedValue({
			...quota,
			configured_monthly_credit_limit: null,
			configured_weekly_credit_limit: null,
			monthly_credit_limit: '100000',
			monthly_limit_source: 'default',
			weekly_limit_source: 'default'
		});
	});

	afterEach(cleanup);

	it('rejects a foreign-domain user page before exposing quota actions', async () => {
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.startsWith('/api/v1/admin/users?')
			? { ...users, items: [{ ...users.items[0], domain_id: 'tenant-b' }] } : quotaList));
		render(QuotaPage, { domainId: 'tenant-a' });
		await screen.findByText(t('adminQuotas.loadFailed'));
		await waitFor(() => expect(screen.queryByText('alice')).toBeNull());
		expect(screen.queryByRole('button', { name: '편집' })).toBeNull();
	});

	it('does not submit a confirmed reset after the selected domain unmounts', async () => {
		const confirmation = Promise.withResolvers<boolean>();
		mocks.confirm.mockReturnValue(confirmation.promise);
		const view = render(QuotaPage, { domainId: 'tenant-a' });
		const alice = (await screen.findByText('alice')).closest('tr')!;
		await fireEvent.click(within(alice).getByRole('button', { name: '기본값 복원' }));
		view.unmount();
		confirmation.resolve(true);
		await confirmation.promise;
		expect(mocks.delete).not.toHaveBeenCalled();
	});

	it('separates the system default from personal quota edits', async () => {
		render(QuotaPage, { domainId: 'tenant-a' });

		const alice = (await screen.findByText('alice')).closest('tr');
		const bob = screen.getByText('bob').closest('tr');
		expect(alice).not.toBeNull();
		expect(bob).not.toBeNull();
		expect(within(alice!).getByText('5,000')).toBeTruthy();
		expect(within(bob!).getByText('100,000')).toBeTruthy();
		expect(within(bob!).getAllByText('기본값')).toHaveLength(2);
		expect(within(bob!).getByText('월 한도 내 무제한')).toBeTruthy();

		await fireEvent.click(within(bob!).getByRole('button', { name: '편집' }));
		await fireEvent.input(screen.getByLabelText('개인 월 한도(크레딧)'), { target: { value: '3000' } });
		await fireEvent.input(screen.getByLabelText('개인 주간 한도(크레딧)'), { target: { value: '700' } });
		await fireEvent.click(screen.getByRole('button', { name: '저장' }));

		await waitFor(() => {
			expect(mocks.put).toHaveBeenCalledWith(
				'/api/v1/chat/admin/quotas/u2',
				{ monthly_credit_limit: '3000', weekly_credit_limit: '700' },
				'browser-token',
				'project-1'
			);
		});
	});

	it('shows each domain user actual usage against the provided limit', async () => {
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.startsWith('/api/v1/admin/users?')
			? users : { ...quotaList, items: [{ ...quota, month_credited_cost: '4200', week_credited_cost: '600', weekly_credit_limit: '1000', weekly_limit_source: 'user',
				month_wallet_credited_cost: '200', month_domain_credited_cost: '4000', week_wallet_credited_cost: '600', week_domain_credited_cost: '0' }] }));
		render(QuotaPage, { domainId: 'tenant-a' });
		const alice = (await screen.findByText('alice')).closest('tr')!;
		const bob = screen.getByText('bob').closest('tr')!;
		expect(within(alice).getByRole('progressbar', { name: '이번 달 사용' }).getAttribute('aria-valuenow')).toBe('84');
		expect(within(alice).getByRole('progressbar', { name: '이번 주 사용' }).getAttribute('aria-valuenow')).toBe('60');
		expect(within(alice).getByText('4,200')).toBeTruthy();
		expect(within(alice).getByText('지갑 200 · 도메인 풀 4,000')).toBeTruthy();
		expect(within(alice).getByText('지갑 600 · 도메인 풀 0')).toBeTruthy();
		// A user without a personal row still shows the system default as the provided limit with zero use.
		expect(within(bob).getByRole('progressbar', { name: '이번 달 사용' }).getAttribute('aria-valuenow')).toBe('0');
		expect(within(bob).queryByRole('progressbar', { name: '이번 주 사용' })).toBeNull();
	});

	it('measures the weekly limit against wallet-paid usage only, as Lumen enforces it', async () => {
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.startsWith('/api/v1/admin/users?')
			? users : { ...quotaList, items: [{ ...quota, weekly_credit_limit: '1000', weekly_limit_source: 'user', month_credited_cost: '1600', week_credited_cost: '1500',
				month_wallet_credited_cost: '500', month_domain_credited_cost: '1100', week_wallet_credited_cost: '400', week_domain_credited_cost: '1100' }] }));
		render(QuotaPage, { domainId: 'tenant-a' });
		const alice = (await screen.findByText('alice')).closest('tr')!;
		// 1,500 credits in total exceed the 1,000 weekly limit, but only the 400 wallet-paid ones count against it.
		expect(within(alice).getByRole('progressbar', { name: '이번 주 사용' }).getAttribute('aria-valuenow')).toBe('40');
		expect(within(alice).getByText('지갑 400 · 도메인 풀 1,100')).toBeTruthy();
	});

	it('preserves the default monthly cap when only the weekly limit is edited', async () => {
		render(QuotaPage, { domainId: 'tenant-a' });

		const bob = (await screen.findByText('bob')).closest('tr');
		await fireEvent.click(within(bob!).getByRole('button', { name: '편집' }));
		expect((screen.getByLabelText('개인 월 한도(크레딧)') as HTMLInputElement).value).toBe('100000');

		await fireEvent.input(screen.getByLabelText('개인 주간 한도(크레딧)'), { target: { value: '700' } });
		await fireEvent.click(screen.getByRole('button', { name: '저장' }));

		await waitFor(() => {
			expect(mocks.put).toHaveBeenCalledWith(
				'/api/v1/chat/admin/quotas/u2',
				{ monthly_credit_limit: '100000', weekly_credit_limit: '700' },
				'browser-token',
				'project-1'
			);
		});
	});

	it('updates the system default independently and resets a personal override', async () => {
		render(QuotaPage, { domainId: 'tenant-a' });
		await screen.findByText('alice');

		await fireEvent.input(screen.getByLabelText('기본 월 한도(크레딧)'), { target: { value: '80000' } });
		await fireEvent.click(screen.getByRole('button', { name: '기본값 저장' }));
		await waitFor(() => {
			expect(mocks.put).toHaveBeenCalledWith(
				'/api/v1/chat/admin/quotas/defaults',
				{ monthly_credit_limit: '80000' },
				'browser-token',
				'project-1'
			);
		});

		const alice = screen.getByText('alice').closest('tr');
		await fireEvent.click(within(alice!).getByRole('button', { name: '기본값 복원' }));
		await waitFor(() => {
			expect(mocks.delete).toHaveBeenCalledWith(
				'/api/v1/chat/admin/quotas/u1',
				'browser-token',
				'project-1'
			);
		});
	});

	it('opens timestamped per-user model and source usage detail', async () => {
		render(QuotaPage, { domainId: 'tenant-a' });
		const alice = (await screen.findByText('alice')).closest('tr');

		await fireEvent.click(within(alice!).getByRole('button', { name: '사용량' }));

		expect(await screen.findByRole('dialog', { name: '사용자 사용량 상세' })).toBeTruthy();
		expect((await screen.findAllByText('gpt-5.4')).length).toBeGreaterThanOrEqual(2);
		expect(screen.getAllByText('API').length).toBeGreaterThan(0);
		expect(screen.getAllByText(/key #3/).length).toBeGreaterThan(0);
		expect(screen.getAllByText('150').length).toBeGreaterThan(0);
		expect(mocks.get).toHaveBeenCalledWith(
			expect.stringMatching(/^\/api\/v1\/chat\/admin\/stats\/users\/u1\?range=30d&limit=50/),
			'browser-token',
			'project-1'
		);
	});

	it('loads one bounded user page and navigates markers without mislabeling later users', async () => {
		const pageTwoQuota = {
			...quota,
			user_id: 'u2',
			monthly_credit_limit: '7000',
			configured_monthly_credit_limit: '7000',
			month_credited_cost: '3',
			week_credited_cost: '1'
		};
		mocks.get.mockImplementation((path: string) => {
			if (path === '/api/v1/admin/users?domain_id=tenant-a&limit=20') {
				return Promise.resolve({ items: [users.items[0]], next_marker: 'u1', count: 1 });
			}
			if (path === '/api/v1/admin/users?domain_id=tenant-a&limit=20&marker=u1') {
				return Promise.resolve({ items: [users.items[1]], next_marker: null, count: 1 });
			}
			if (path === '/api/v1/chat/admin/quotas') {
				return Promise.resolve({ ...quotaList, items: [quota, pageTwoQuota] });
			}
			return Promise.resolve({});
		});

		render(QuotaPage, { domainId: 'tenant-a' });

		expect(await screen.findByText('alice')).toBeTruthy();
		expect(screen.queryByText('bob')).toBeNull();
		expect(screen.queryByText('미확인 사용자')).toBeNull();
		expect(mocks.get).toHaveBeenCalledWith(
			'/api/v1/admin/users?domain_id=tenant-a&limit=20',
			'browser-token',
			'project-1'
		);
		expect(screen.getByText('페이지 1')).toBeTruthy();

		await fireEvent.click(screen.getByRole('button', { name: '다음 →' }));
		expect(await screen.findByText('bob')).toBeTruthy();
		expect(screen.queryByText('alice')).toBeNull();
		expect(screen.getByText('7,000')).toBeTruthy();
		expect(screen.getByText('페이지 2')).toBeTruthy();
		expect(mocks.get).toHaveBeenCalledWith(
			'/api/v1/admin/users?domain_id=tenant-a&limit=20&marker=u1',
			'browser-token',
			'project-1'
		);

		await fireEvent.click(screen.getByRole('button', { name: '← 이전' }));
		expect(await screen.findByText('alice')).toBeTruthy();
		expect(screen.getByText('페이지 1')).toBeTruthy();
	});

	it('retains page two for a token rotation but resets a changed scope to page one', async () => {
		const pendingPage = Promise.withResolvers<Record<string, unknown>>();
		const pageTwoQuota = {
			...quota,
			user_id: 'u2',
			monthly_credit_limit: '7000',
			configured_monthly_credit_limit: '7000'
		};
		mocks.get.mockImplementation((path: string) => {
			if (path === '/api/v1/admin/users?domain_id=tenant-a&limit=20') {
				return Promise.resolve({ items: [users.items[0]], next_marker: 'u1', count: 1 });
			}
			if (path === '/api/v1/admin/users?domain_id=tenant-a&limit=20&marker=u1') {
				return pendingPage.promise;
			}
			if (path === '/api/v1/chat/admin/quotas') {
				return Promise.resolve({ ...quotaList, items: [quota, pageTwoQuota] });
			}
			return Promise.resolve({});
		});

		render(QuotaPage, { domainId: 'tenant-a' });
		await screen.findByText('alice');
		await fireEvent.click(screen.getByRole('button', { name: '다음 →' }));
		mocks.auth.set({ token: 'navigation-token', userId: 'user-1', projectId: 'project-1', isSystemAdmin: true });
		await waitFor(() => expect(screen.queryByText('bob')).toBeNull());
		pendingPage.resolve({ items: [users.items[1]], next_marker: null, count: 1 });
		await screen.findByText('bob');
		expect(screen.getByText('페이지 2')).toBeTruthy();

		mocks.auth.set({ token: 'refreshed-token', userId: 'user-1', projectId: 'project-1', isSystemAdmin: true });
		await waitFor(() => {
			expect(mocks.get).toHaveBeenCalledWith(
				'/api/v1/admin/users?domain_id=tenant-a&limit=20&marker=u1',
				'refreshed-token',
				'project-1'
			);
		});
		expect(await screen.findByText('bob')).toBeTruthy();
		expect(screen.getByText('페이지 2')).toBeTruthy();

		mocks.auth.set({ token: 'project-two-token', userId: 'user-1', projectId: 'project-2', isSystemAdmin: true });
		await waitFor(() => {
			expect(mocks.get).toHaveBeenCalledWith(
				'/api/v1/admin/users?domain_id=tenant-a&limit=20',
				'project-two-token',
				'project-2'
			);
		});
		expect(await screen.findByText('alice')).toBeTruthy();
		expect(screen.getByText('페이지 1')).toBeTruthy();
	});

	it('announces only the quota action that is in flight and clears it on completion', async () => {
		const defaultSave = Promise.withResolvers<unknown>();
		const personalSave = Promise.withResolvers<unknown>();
		const reset = Promise.withResolvers<unknown>();
		mocks.put.mockImplementation((path: string) => path.endsWith('/defaults') ? defaultSave.promise : personalSave.promise);
		mocks.delete.mockReturnValue(reset.promise);
		render(QuotaPage, { domainId: 'tenant-a' });
		let alice = (await screen.findByText('alice')).closest('tr')!;
		let bob = screen.getByText('bob').closest('tr')!;

		await fireEvent.click(screen.getByRole('button', { name: '기본값 저장' }));
		expect(screen.getByRole('button', { name: '저장 중…' }).getAttribute('aria-busy')).toBe('true');
		expect(screen.getByRole('button', { name: '저장 중…' }).textContent).toContain('저장 중…');
		expect(within(alice).getByRole('button', { name: '기본값 복원' }).getAttribute('aria-busy')).toBe('false');
		defaultSave.resolve({ default_monthly_credit_limit: '100000' });
		await screen.findByRole('button', { name: '기본값 저장' });
		alice = (await screen.findByText('alice')).closest('tr')!;
		bob = screen.getByText('bob').closest('tr')!;

		await fireEvent.click(within(alice).getByRole('button', { name: '기본값 복원' }));
		const resetting = await within(alice).findByRole('button', { name: '복원 중…' });
		expect(resetting.getAttribute('aria-busy')).toBe('true');
		expect(within(bob).getByRole('button', { name: '기본값 복원' }).getAttribute('aria-busy')).toBe('false');
		reset.resolve({ ...quota, configured_monthly_credit_limit: null, configured_weekly_credit_limit: null, monthly_limit_source: 'default', weekly_limit_source: 'default' });
		await within(alice).findByRole('button', { name: '기본값 복원' });

		await fireEvent.click(within(bob).getByRole('button', { name: '편집' }));
		await fireEvent.click(screen.getByRole('button', { name: '저장' }));
		expect(screen.getByRole('button', { name: '저장 중…' }).getAttribute('aria-busy')).toBe('true');
		personalSave.resolve({ ...quota, user_id: 'u2' });
		await waitFor(() => expect(screen.queryByRole('dialog', { name: '사용자 쿼터 편집' })).toBeNull());
		expect(screen.queryByText('저장 중…')).toBeNull();
	});

	it('announces history pagination until the next usage page is received', async () => {
		const nextPage = Promise.withResolvers<unknown>();
		mocks.get.mockImplementation((path: string) => {
			if (path.startsWith('/api/v1/admin/users?')) return Promise.resolve(users);
			if (path === '/api/v1/chat/admin/quotas') return Promise.resolve(quotaList);
			if (path.includes('before_id=')) return nextPage.promise;
			return Promise.resolve({ ...usageDetail, next_before_id: 9 });
		});
		render(QuotaPage, { domainId: 'tenant-a' });
		const alice = (await screen.findByText('alice')).closest('tr')!;
		await fireEvent.click(within(alice).getByRole('button', { name: '사용량' }));
		await fireEvent.click(await screen.findByRole('button', { name: '이전 기록 더 보기' }));
		expect(screen.getByRole('button', { name: '불러오는 중…' }).getAttribute('aria-busy')).toBe('true');
		expect(screen.getByRole('button', { name: '불러오는 중…' }).textContent).toContain('불러오는 중…');
		nextPage.resolve({ ...usageDetail, records: [], next_before_id: null });
		await waitFor(() => expect(screen.queryByRole('button', { name: '불러오는 중…' })).toBeNull());
		expect(screen.queryByText('불러오는 중…')).toBeNull();
	});
});
