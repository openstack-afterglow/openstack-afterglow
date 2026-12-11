import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { get, writable } from 'svelte/store';

type ChartSnapshot = { data: Record<string, unknown>[] };
const mocks = vi.hoisted(() => ({ get: vi.fn(), charts: [] as { data: Record<string, unknown>[] }[] }));
vi.mock('$lib/stores/auth', () => {
	return { auth: writable({ token: 'token', projectId: 'project', userId: 'admin', sessionId: 'session', identityDomainId: 'home', domainId: 'working', isSystemAdmin: true }), authReady: writable(true), projectSwitching: writable(false), logoutInProgress: writable(false) };
});
vi.mock('$lib/api/client', () => ({ api: { get: mocks.get }, ApiError: class extends Error {
	constructor(public status: number, message: string) { super(message); }
} }));
vi.mock('$lib/components/charts/runtime', () => ({
	mountChart: (_element: unknown, spec: ChartSnapshot) => {
		if (Array.isArray(spec.data)) mocks.charts.push(spec);
		return { update: (next: ChartSnapshot) => { if (Array.isArray(next.data)) mocks.charts.push(next); }, destroy: () => undefined };
	},
}));

import StatsPage from '$lib/components/admin/chat/AdminChatStatsPage.svelte';
import { auth, authReady, projectSwitching, logoutInProgress } from '$lib/stores/auth';
import { setAdminInventoryScope } from '$lib/stores/adminInventoryScope';
import { t } from '$lib/i18n/ns/chat-studio';
import { t as common } from '$lib/i18n/ns/common';
import { t as usageT } from '$lib/i18n/ns/admin-chat-usage';
import { ApiError } from '$lib/api/client';
import { tick } from 'svelte';

const usage = {
	prompt_tokens: 60, completion_tokens: 40, total_tokens: 100,
	credited_cost: 1, raw_cost: 0.001, request_count: 1, unpriced_requests: 0
};
const response = {
	range: '30d', project_id: null,
	overview: { ...usage, active_users: 20, conversation_count: 20, by_source: [] },
	by_model: [
		{ ...usage, model_name: 'model-a' },
		{ ...usage, model_name: 'model-b', total_tokens: 25 }
	],
	monthly: [], timeseries: [], projects: [], by_user: []
};
const manyModels = Array.from({ length: 14 }, (_, index) => ({ ...usage, model_name: `model-${String(index).padStart(2, '0')}`, total_tokens: 1000 - index }));

// Model names also appear as options of the chart's model filter; the table cell is the one under test.
const inTable = (element: HTMLElement) => element.tagName !== 'OPTION' && element.closest('td') !== null;
const modelCell = async (name: string) => (await screen.findAllByText(name)).find(inTable) as HTMLElement;
const hasModel = (name: string) => screen.queryAllByText(name).some(inTable);

describe('chat admin statistics activity', () => {
	beforeEach(() => {
		auth.set({ token: 'token', projectId: 'project', userId: 'admin', sessionId: 'session', identityDomainId: 'home', domainId: 'working', isSystemAdmin: true } as never);
		authReady.set(true); projectSwitching.set(false); logoutInProgress.set(false);
		setAdminInventoryScope('', '');
		mocks.get.mockReset();
		mocks.get.mockImplementation((path: string) => {
			if (path.includes('/timeseries?')) return Promise.resolve({ series: [] });
			return Promise.resolve(response);
		});
	});
	afterEach(cleanup);

	it('keeps overview and chart activity tied to their requests', async () => {
		const overview = Promise.withResolvers<unknown>();
		const chart = Promise.withResolvers<unknown>();
		mocks.get.mockImplementation((path: string) => path.includes('/timeseries?') ? chart.promise : overview.promise);
		render(StatsPage);
		expect((await screen.findByRole('status')).textContent).toContain('불러오는 중…');
		expect(screen.queryByText('사용량 데이터가 없습니다')).toBeNull();
		overview.resolve(response);
		await screen.findByRole('meter', { name: 'model-a 상대 토큰 사용량' });
		await waitFor(() => expect(screen.getByRole('status').textContent).toContain('1시간 사용량을 불러오는 중…'));
		chart.resolve({ series: [] });
		await screen.findByText('표시할 1시간 데이터가 없습니다.');
		expect(screen.queryByRole('status')).toBeNull();
	});

	it('shows only the top models until the administrator asks for all of them', async () => {
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.includes('/timeseries?') ? { series: [] } : { ...response, by_model: manyModels }));
		render(StatsPage);
		await modelCell('model-00');
		expect(hasModel('model-09')).toBe(true);
		expect(hasModel('model-10')).toBe(false);

		await fireEvent.click(screen.getByRole('button', { name: t('adminStats.showAllModels', { count: 14 }) }));
		expect(hasModel('model-13')).toBe(true);
		await fireEvent.click(screen.getByRole('button', { name: t('adminStats.showTopModels', { count: 10 }) }));
		expect(hasModel('model-13')).toBe(false);
	});

	it('does not offer the toggle for a short list and searches across every model', async () => {
		render(StatsPage);
		await modelCell('model-a');
		expect(screen.queryByRole('button', { name: /전체 보기/ })).toBeNull();

		cleanup();
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.includes('/timeseries?') ? { series: [] } : { ...response, by_model: manyModels }));
		render(StatsPage);
		const first = await modelCell('model-00');
		const search = within(first.closest('section')!).getByRole('searchbox', { name: common('table.search') });
		await fireEvent.input(search, { target: { value: '^model-13$' } });
		// A search is not limited to the visible top models.
		expect(await modelCell('model-13')).toBeTruthy();
		expect(hasModel('model-00')).toBe(false);
	});

	it('has no per-user section and asks Lumen to skip the per-user aggregate', async () => {
		render(StatsPage);
		await modelCell('model-a');
		expect(screen.queryByText(t('adminStats.user'))).toBeNull();
		expect(screen.queryByRole('button', { name: t('adminStats.loadMore') })).toBeNull();
		const call = mocks.get.mock.calls.find(([path]) => path.includes('/stats?'));
		expect(new URL(call![0], 'https://test.invalid').searchParams.get('user_limit')).toBe('0');
		expect(mocks.get.mock.calls.some(([path]) => path.includes('/stats/users?'))).toBe(false);
	});

	it('names relative token meters and preserves the actual token count', async () => {
		render(StatsPage);
		const a = await screen.findByRole('meter', { name: 'model-a 상대 토큰 사용량' });
		const b = screen.getByRole('meter', { name: 'model-b 상대 토큰 사용량' });
		expect(a.getAttribute('aria-valuenow')).toBe('100');
		expect(b.getAttribute('aria-valuenow')).toBe('25');
		expect(b.getAttribute('aria-valuetext')).toBe('25 토큰');
	});

	it('stacks measured token sources without inventing zero-valued missing buckets', async () => {
		mocks.charts.length = 0;
		const now = new Date();
		const bucket = `${now.toISOString().slice(0, 10)} ${now.toISOString().slice(11, 13)}:00:00`;
		mocks.get.mockImplementation((path: string) => path.includes('/timeseries?')
			? Promise.resolve({ series: [
				{ ...usage, bucket, source: 'web' },
				{ ...usage, bucket, source: 'api', prompt_tokens: 20, completion_tokens: 10, total_tokens: 30 },
			] })
			: Promise.resolve(response));
		render(StatsPage);
		await waitFor(() => {
			expect(mocks.charts.at(-1)?.data.at(-1)).toMatchObject({ prompt_tokens: 80, completion_tokens: 50 });
		});
		expect(mocks.charts.at(-1)?.data.at(-2)).toMatchObject({ prompt_tokens: null, completion_tokens: null });
		expect(screen.queryByText('차트 데이터 보기')).toBeNull();
	});

	it('sends the independent domain and project intersection on overview and chart', async () => {
		setAdminInventoryScope('domain-a', 'project-a');
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.includes('/timeseries?') ? { series: [] } : response));
		render(StatsPage);
		await modelCell('model-a');
		for (const segment of ['/stats?', '/stats/timeseries?']) {
			const call = mocks.get.mock.calls.find(([path]) => path.includes(segment));
			expect(call).toBeTruthy();
			const url = new URL(call![0], 'https://test.invalid');
			expect(url.searchParams.get('domain_id')).toBe('domain-a');
			expect(url.searchParams.get('project_id')).toBe('project-a');
			expect(call!.slice(1)).toEqual(['token', 'project']);
		}
	});

	it.each(['sessionId', 'userId', 'identityDomainId', 'domainId', 'projectId'] as const)('does not publish an old overview after %s ABA', async key => {
		const old = Promise.withResolvers<unknown>();
		mocks.get.mockImplementation((path: string) => path.includes('/timeseries?') ? Promise.resolve({ series: [] }) : old.promise);
		render(StatsPage);
		await waitFor(() => expect(mocks.get).toHaveBeenCalled());
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.includes('/timeseries?') ? { series: [] } : { ...response, by_model: [{ ...usage, model_name: 'fresh-model' }] }));
		let previous: unknown;
		auth.update(state => { previous = state[key]; return { ...state, [key]: 'changed' }; });
		auth.update(state => ({ ...state, [key]: previous }));
		await tick(); await tick();
		old.resolve(response); await tick(); await tick();
		expect(hasModel('model-a')).toBe(false);
	});

	it('retains same-owner reads and view conditions across bearer renewal', async () => {
		const pending = Promise.withResolvers<unknown>();
		mocks.get.mockImplementation((path: string) => path.includes('/timeseries?') ? Promise.resolve({ series: [] }) : pending.promise);
		render(StatsPage);
		await waitFor(() => expect(mocks.get.mock.calls.some(([path]) => path.includes('/stats?'))).toBe(true));
		auth.update(state => ({ ...state, token: 'renewed-token' }));
		await tick();
		pending.resolve({ ...response, by_model: manyModels });
		const first = await modelCell('model-00');
		const section = first.closest('section')!;
		const search = within(section).getByRole('searchbox', { name: common('table.search') }) as HTMLInputElement;
		await fireEvent.input(search, { target: { value: '^model-00' } });
		expect(within(section).queryByRole('cell', { name: /^model-01/ })).toBeNull();
		auth.update(state => ({ ...state, token: 'latest-token' }));
		await tick();
		expect(search.value).toBe('^model-00');
		expect(within(section).getByRole('cell', { name: /^model-00/ })).toBe(first.closest('td'));
	});

	it.each([false, true])('keeps retained model conditions removable after an empty source result (whole report empty=%s)', async allEmpty => {
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.includes('/timeseries?') ? { series: [] } : { ...response, by_model: manyModels }));
		render(StatsPage);
		const model = await modelCell('model-00');
		const initialSection = model.closest('section')!;
		await fireEvent.input(within(initialSection).getByRole('searchbox', { name: common('table.search') }), { target: { value: '^model-00' } });
		const filterName = common('table.filterColumn', { column: t('adminStats.model') });
		await fireEvent.click(within(initialSection).getByRole('button', { name: filterName }));
		let popup = screen.getByRole('dialog', { name: filterName });
		await fireEvent.click(within(popup).getByRole('button', { name: common('table.selectNone') }));
		await fireEvent.click(within(popup).getByRole('checkbox', { name: 'model-00' }));
		await fireEvent.click(within(popup).getByRole('button', { name: common('actions.close') }));
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.includes('/timeseries?') ? { series: [] } : { ...response, by_model: [], overview: { ...response.overview, request_count: allEmpty ? 0 : 1 } }));
		await fireEvent.click(screen.getByRole('button', { name: t('adminStats.range90Days') }));
		await screen.findAllByText(t('adminStats.modelEmpty'));
		const retainedSearch = screen.getAllByRole('searchbox', { name: common('table.search') }).find(input => (input as HTMLInputElement).value === '^model-00') as HTMLInputElement;
		expect(retainedSearch).toBeTruthy();
		const currentSection = retainedSearch.closest('section')!;
		await fireEvent.click(within(currentSection).getByRole('button', { name: filterName }));
		popup = screen.getByRole('dialog', { name: filterName });
		expect((within(popup).getByRole('checkbox', { name: 'model-00' }) as HTMLInputElement).checked).toBe(true);
		await fireEvent.click(within(popup).getByRole('button', { name: common('table.resetFilter') }));
		expect(within(popup).queryByRole('checkbox', { name: 'model-00' })).toBeNull();
	});

	it('clears private rows on authority loss and distinguishes denial from verified empty usage', async () => {
		render(StatsPage); await modelCell('model-a');
		auth.update(state => ({ ...state, isSystemAdmin: false }));
		await tick();
		expect(hasModel('model-a')).toBe(false);
		expect(screen.queryByText(t('adminStats.emptyTitle'))).toBeNull();
		const count = mocks.get.mock.calls.length;
		projectSwitching.set(true); await tick();
		expect(mocks.get.mock.calls).toHaveLength(count);
	});

	it.each([403, 503])('keeps native HTTP %s separate from platform authority and verified empty usage', async status => {
		const detail = 'native policy detail <script>not executable</script>\nsecond line';
		mocks.get.mockRejectedValue(new ApiError(status, detail));
		render(StatsPage);
		const notice = await screen.findByTestId('lumen-stats-failure');
		expect(notice.dataset.status).toBe(String(status));
		expect(notice.textContent).toContain(usageT(status === 403 ? 'stats.deniedTitle' : 'stats.unavailableTitle'));
		if (status === 403) expect(notice.textContent).toContain('system:admin');
		else {
			expect(notice.textContent).not.toContain('system:admin');
			expect(notice.textContent).not.toContain(usageT('stats.scopeRecovery'));
		}
		expect(notice.querySelector('pre')?.textContent).toBe(`HTTP ${status}\n${detail}`);
		expect(notice.querySelector('script')).toBeNull();
		expect(screen.queryByText(t('adminStats.emptyTitle'))).toBeNull();
		expect(get(auth).isSystemAdmin).toBe(true);
		expect(get(auth).token).toBe('token');
		expect(screen.getByTestId('lumen-stats-scope').textContent).toContain('project');
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.includes('/timeseries?') ? { series: [] } : response));
		await fireEvent.click(screen.getByRole('button', { name: usageT('stats.refresh') }));
		await modelCell('model-a');
		expect(screen.queryByTestId('lumen-stats-failure')).toBeNull();
	});


	it('keeps a newer model chart when the earlier chart finishes late', async () => {
		render(StatsPage); await modelCell('model-a');
		const old = Promise.withResolvers<unknown>();
		mocks.get.mockImplementation((path: string) => path.includes('model_name=model-a') ? old.promise : Promise.resolve({ series: [] }));
		await fireEvent.change(screen.getByLabelText(t('adminStats.selectModel')), { target: { value: 'model-a' } });
		await fireEvent.change(screen.getByLabelText(t('adminStats.selectModel')), { target: { value: 'model-b' } });
		await screen.findByText(t('adminStats.chartEmpty', { granularity: t('adminStats.bucketHour') }));
		old.reject(new Error('obsolete chart')); await tick(); await tick();
		expect(screen.queryByText(t('adminStats.timeSeriesLoadFailed'))).toBeNull();
	});
	it.each(['scope', 'range'] as const)('drops a pending overview after independent %s ABA', async kind => {
		const old = Promise.withResolvers<unknown>();
		mocks.get.mockImplementation((path: string) => path.includes('/timeseries?') ? Promise.resolve({ series: [] }) : old.promise);
		render(StatsPage); await waitFor(() => expect(mocks.get).toHaveBeenCalled());
		mocks.get.mockImplementation((path: string) => Promise.resolve(path.includes('/timeseries?') ? { series: [] } : { ...response, by_model: [{ ...usage, model_name: 'fresh-model' }] }));
		if (kind === 'scope') { setAdminInventoryScope('other', ''); setAdminInventoryScope('', ''); }
		else { screen.getByRole('button', { name: t('adminStats.range90Days') }).click(); screen.getByRole('button', { name: t('adminStats.range30Days') }).click(); }
		await tick(); await tick(); old.resolve(response); await tick(); await tick();
		expect(hasModel('model-a')).toBe(false);
	});
	it.each(['scope', 'range', 'auth'] as const)('drops a pending timeseries failure after %s ABA', async kind => {
		const old = Promise.withResolvers<unknown>(); let first = true;
		mocks.get.mockImplementation((path: string) => {
			if (path.includes('/timeseries?')) { if (first) { first = false; return old.promise; } return Promise.resolve({ series: [] }); }
			return Promise.resolve(response);
		});
		render(StatsPage); await modelCell('model-a');
		if (kind === 'scope') { setAdminInventoryScope('other', ''); setAdminInventoryScope('', ''); }
		else if (kind === 'range') { screen.getByRole('button', { name: t('adminStats.range90Days') }).click(); screen.getByRole('button', { name: t('adminStats.range30Days') }).click(); }
		else { auth.update(state => ({ ...state, projectId: 'other' })); auth.update(state => ({ ...state, projectId: 'project' })); }
		await screen.findByText(t('adminStats.chartEmpty', { granularity: t('adminStats.bucketHour') }));
		old.reject(new Error('obsolete chart')); await tick(); await tick();
		expect(screen.queryByText(t('adminStats.timeSeriesLoadFailed'))).toBeNull();
	});
});
