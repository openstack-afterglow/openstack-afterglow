import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { writable } from 'svelte/store';

type Spec = { data: Record<string, unknown>[]; series: { key: string; color: string }[] };
const mocks = vi.hoisted(() => ({ get: vi.fn(), charts: [] as unknown[] }));
vi.mock('$lib/components/charts/runtime', () => ({
	mountChart: (_element: unknown, spec: unknown) => {
		mocks.charts.push(spec);
		return { update: (next: unknown) => { mocks.charts.push(next); }, destroy: () => undefined };
	},
}));
vi.mock('$lib/stores/auth', () => ({ auth: writable({ token: 'token', projectId: 'project' }) }));
vi.mock('$lib/api/client', () => ({ api: { get: mocks.get } }));

import ChatRatesPanel from '../ChatRatesPanel.svelte';
import { formatLimitTime, limitLabel, type UsageRates } from '$lib/api/chatLimits';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/chat-limits';
import { t as settingsT } from '$lib/i18n/ns/chat-settings';

const counters = { requests: 0, limited: 0, errors: 0, input_tokens: 0, cached_input_tokens: 0, output_tokens: 0 };
function rates(overrides: Partial<UsageRates> = {}): UsageRates {
	return {
		generated_at: '2026-12-25T03:00:00Z', window: 'hour', bucket: 'minute', view: 'self',
		current: {
			minute: { ...counters, requests: 7 },
			hour: { requests: 340, limited: 289, errors: 2, input_tokens: 81_234, cached_input_tokens: 61_111, output_tokens: 4_321 },
			day: { ...counters, requests: 9_001 }
		},
		peak: { rpm: 42, tpm: 98_765, at: '2026-12-25T02:30:00Z' },
		series: [
			{ start: '2026-12-25T02:58:00Z', requests: 10, success: 2, lumen_limited: 5, provider_limited: 2, errors: 1, input_tokens: 100, cached_input_tokens: 40, output_tokens: 20 },
			{ start: '2026-12-25T02:59:00Z', requests: 0, success: 0, lumen_limited: 0, provider_limited: 0, errors: 0, input_tokens: 0, cached_input_tokens: 0, output_tokens: 0 }
		],
		models: [
			{ model: 'quiet', requests: 1, limited: 0, errors: 0, input_tokens: 1, output_tokens: 1 },
			{ model: 'busy', requests: 9, limited: 7, errors: 1, input_tokens: 99, output_tokens: 19 }
		],
		limits: [], request_limits: { rpm: null, tpm: null, enforced: false }, provider_limits: [], history_starts_at: null,
		...overrides
	};
}
let answer: () => Promise<unknown>;
const ratesCalls = () => mocks.get.mock.calls.map(([path]) => String(path)).filter((path) => path.includes('/usage/rates'));

beforeEach(() => {
	localStorage.clear();
	mocks.charts.length = 0;
	mocks.get.mockReset();
	answer = async () => rates();
	mocks.get.mockImplementation((path: string) => path.includes('/usage/keys')
		? Promise.resolve({ keys: [{ api_key_id: 4, name: 'CLI', key_prefix: 'lm' }, { api_key_id: 5, name: null, key_prefix: null }] })
		: answer());
});
afterEach(() => { cleanup(); vi.useRealTimers(); });

describe('Lumen rate and limits view', () => {
	it('shows current traffic with split tokens, the peak, outcomes and models', async () => {
		render(ChatRatesPanel);
		const current = await screen.findByRole('table', { name: t('current.title') });
		const hour = within(current).getByRole('rowheader', { name: t('window.hour') }).closest('tr') as HTMLElement;
		expect(within(hour).getAllByRole('cell').map((cell) => cell.textContent)).toEqual(['340', '289', '2', '81,234', '61,111', '4,321']);
		expect(screen.getByText('98,765')).toBeTruthy();
		expect(screen.getByText(t('peak.at', { time: formatLimitTime('2026-12-25T02:30:00Z') }))).toBeTruthy();
		await waitFor(() => expect(mocks.charts.length).toBeGreaterThan(0));
		const chart = mocks.charts.at(-1) as Spec;
		expect(chart.series.map((series) => series.key)).toEqual(['success', 'lumen_limited', 'provider_limited', 'errors']);
		expect(new Set(chart.series.map((series) => series.color)).size).toBe(4);
		expect(chart.data[0]).toMatchObject({ success: 2, lumen_limited: 5, provider_limited: 2, errors: 1 });
		// Outcomes are also text, never colour alone.
		expect(screen.getByText(t('outcome.lumen'), { selector: 'li' }).textContent).toContain('5');
		const models = screen.getByRole('table', { name: t('models.title') });
		expect(within(models).getAllByRole('rowheader').map((cell) => cell.textContent)).toEqual(['busy', 'quiet']);
		expect(screen.getByText(`${t('limits.noMinuteLimit')} ${t('limits.hold')}`)).toBeTruthy();
	});

	it('explains an empty period without drawing a flat chart', async () => {
		answer = async () => rates({ series: [], models: [], history_starts_at: '2026-12-24T00:00:00Z' });
		render(ChatRatesPanel);
		expect(await screen.findAllByText(t('chart.empty'))).toHaveLength(2);
		expect(mocks.charts).toHaveLength(0);
		expect(screen.getByText(t('limits.empty'))).toBeTruthy();
		expect(screen.getByText(t('provider.empty'))).toBeTruthy();
		expect(screen.getByText(t('history', { time: formatLimitTime('2026-12-24T00:00:00Z') }))).toBeTruthy();
	});

	it('names a blocked limit with its numbers and local reset time', async () => {
		answer = async () => rates({ limits: [
			{ kind: 'user_monthly', api_key_id: null, label: null, used: 10, reserved: 0, limit: null, unit: 'credits', resets_at: null, blocked: false },
			{ kind: 'api_key_weekly', api_key_id: 4, label: 'CLI', used: 70, reserved: 25, limit: 100, unit: 'credits', resets_at: '2026-12-28T00:00:00Z', blocked: true }
		] });
		render(ChatRatesPanel);
		const name = `${limitLabel('api_key_weekly')} · CLI`;
		const alert = await screen.findByRole('alert');
		expect(alert.textContent).toContain(name);
		expect(alert.textContent).toContain(`${t('limits.blocked')} · ${t('chat.resets', { time: formatLimitTime('2026-12-28T00:00:00Z') })}`);
		const entry = screen.getByRole('heading', { level: 4, name }).closest('li') as HTMLElement;
		for (const value of ['70', '25', '5', '100']) expect(within(entry).getByText(t('limits.credits', { value }))).toBeTruthy();
		expect(within(entry).getByText(t('limits.blocked'))).toBeTruthy();
		expect(within(entry).getByRole('meter').getAttribute('aria-valuenow')).toBe('95');
		expect(screen.getAllByRole('heading', { level: 4 })[0].textContent).toBe(name);
		const unlimited = screen.getByRole('heading', { level: 4, name: limitLabel('user_monthly') }).closest('li') as HTMLElement;
		expect(within(unlimited).getAllByText(t('limits.none'))).toHaveLength(2);
	});

	it('marks only an old provider observation and says the limit is shared', async () => {
		const requests = { limit: 1000, remaining: 12, resets_at: '2026-12-25T02:59:30Z' };
		const quota = { requests, input_tokens: null, output_tokens: null, tokens: { limit: null, remaining: 5, resets_at: null } };
		answer = async () => rates({ provider_limits: [
			{ provider: 'anthropic', model: 'fresh', observed_at: '2026-12-25T02:59:00Z', ...quota },
			{ provider: 'openai', model: 'old', observed_at: '2026-12-25T02:50:00Z', ...quota }
		] });
		render(ChatRatesPanel);
		expect(await screen.findByText(t('provider.shared'))).toBeTruthy();
		const entry = (name: string) => screen.getByRole('heading', { level: 4, name }).closest('li') as HTMLElement;
		expect(within(entry('anthropic · fresh')).queryByText(t('provider.stale'))).toBeNull();
		const old = entry('openai · old');
		expect(within(old).getByText(t('provider.stale'))).toBeTruthy();
		expect(within(old).getByText(t('provider.observed', { time: formatLimitTime('2026-12-25T02:50:00Z') }))).toBeTruthy();
		expect(within(old).getByText(t('provider.remaining', { remaining: '12', limit: '1,000' }))).toBeTruthy();
		expect(within(old).getByText(t('provider.remaining', { remaining: '5', limit: '—' }))).toBeTruthy();
	});

	it('sends window, model and API key filters within the domain scope', async () => {
		const onmissing = vi.fn();
		render(ChatRatesPanel, { view: 'domain', onmissing });
		await screen.findByRole('table', { name: t('models.title') });
		expect(ratesCalls()).toEqual(['/api/v1/chat/usage/rates?window=hour&scope=domain']);
		await fireEvent.click(screen.getByRole('button', { name: t('window.month') }));
		await waitFor(() => expect(ratesCalls().at(-1)).toBe('/api/v1/chat/usage/rates?window=month&scope=domain'));
		const controls = document.querySelector('.table-controls') as HTMLElement;
		const choose = async (label: string, option: string) => {
			await fireEvent.click(within(controls).getByRole('button', { name: new RegExp(label) }));
			const popover = await screen.findByRole('dialog');
			await fireEvent.click(within(popover).getByText(option));
			await fireEvent.keyDown(popover, { key: 'Escape' });
		};
		await choose(t('filter.apiKey'), settingsT('usage.keyFallback', { id: 5 }));
		await waitFor(() => expect(ratesCalls().at(-1)).toBe('/api/v1/chat/usage/rates?window=month&api_key_id=5&scope=domain'));
		await choose(t('filter.model'), 'busy');
		await waitFor(() => expect(ratesCalls().at(-1)).toBe('/api/v1/chat/usage/rates?window=month&api_key_id=5&model=busy&scope=domain'));
		// A 404 for a filtered key keeps the view: only an unfiltered 404 means the route is missing.
		answer = async () => { throw new ApiError(404, 'Not Found'); };
		await fireEvent.click(screen.getByRole('button', { name: t('window.day') }));
		expect((await screen.findByRole('alert')).textContent).toContain(t('loadFailed'));
		expect(onmissing).not.toHaveBeenCalled();
	});

	it('reports a missing route and a refused domain view to its owner', async () => {
		const onmissing = vi.fn();
		const ondenied = vi.fn();
		answer = async () => { throw new ApiError(404, 'Not Found'); };
		const missing = render(ChatRatesPanel, { onmissing, ondenied });
		await waitFor(() => expect(onmissing).toHaveBeenCalledOnce());
		missing.unmount();
		answer = async () => { throw new ApiError(403, 'domain_manager_required'); };
		render(ChatRatesPanel, { view: 'domain', onmissing, ondenied });
		await waitFor(() => expect(ondenied).toHaveBeenCalledOnce());
		expect(onmissing).toHaveBeenCalledOnce();
	});

	it('shows a first failure and keeps the last numbers when only a refresh fails', async () => {
		answer = async () => { throw new ApiError(503, 'private upstream text'); };
		render(ChatRatesPanel);
		expect((await screen.findByRole('alert')).textContent).toContain(t('loadFailed'));
		expect(document.body.textContent).not.toContain('private upstream text');
		const refresh = () => fireEvent.click(document.querySelector('.auto-refresh-control button') as HTMLElement);
		answer = async () => rates();
		await refresh();
		await screen.findByText('98,765');
		answer = async () => ({ detail: 'not the contract' });
		await refresh();
		await screen.findByText(t('refreshFailed', { time: formatLimitTime('2026-12-25T03:00:00Z') }));
		expect(screen.getByText('98,765')).toBeTruthy();
	});

	it('refreshes only while the page is visible and stops after leaving', async () => {
		vi.useFakeTimers();
		let hidden = false;
		const visibility = vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden);
		const visibilityChanged = async () => {
			document.dispatchEvent(new Event('visibilitychange'));
			await vi.advanceTimersByTimeAsync(0);
		};
		try {
			const view = render(ChatRatesPanel);
			await vi.advanceTimersByTimeAsync(0);
			expect(ratesCalls()).toHaveLength(1);
			await vi.advanceTimersByTimeAsync(30_000);
			expect(ratesCalls()).toHaveLength(2);
			hidden = true;
			await visibilityChanged();
			await vi.advanceTimersByTimeAsync(300_000);
			expect(ratesCalls()).toHaveLength(2);
			hidden = false;
			await visibilityChanged();
			expect(ratesCalls()).toHaveLength(3);
			view.unmount();
			await visibilityChanged();
			await vi.advanceTimersByTimeAsync(300_000);
			expect(ratesCalls()).toHaveLength(3);
		} finally {
			visibility.mockRestore();
		}
	});
});
