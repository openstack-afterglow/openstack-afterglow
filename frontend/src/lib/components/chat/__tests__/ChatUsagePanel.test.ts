import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { writable } from 'svelte/store';

type UsageSnapshot = { data: Record<string, unknown>[] };
const mocks = vi.hoisted(() => ({ get: vi.fn(), charts: [] as { data: Record<string, unknown>[] }[] }));
vi.mock('$lib/components/charts/runtime', () => ({
	mountChart: (_element: unknown, spec: UsageSnapshot) => {
		mocks.charts.push(spec);
		return { update: (next: UsageSnapshot) => { mocks.charts.push(next); }, destroy: () => undefined };
	},
}));
vi.mock('$lib/stores/auth', () => ({ auth: writable({ token: 'token', projectId: 'project' }) }));
vi.mock('$lib/api/client', () => ({ api: { get: mocks.get } }));
import ChatUsagePanel from '../ChatUsagePanel.svelte';

afterEach(cleanup);
beforeEach(() => { mocks.get.mockReset(); });

describe('chat usage token distribution', () => {
	it('keeps absent and invalid measurements distinct from genuine zero token buckets', async () => {
		mocks.get.mockImplementation((path: string) => {
			if (path.includes('/timeseries?')) return Promise.resolve({ series: [
				{ bucket: '2026-10-01', model_name: 'm1', total_tokens: 50, credited_cost: 1, request_count: 1 },
				{ bucket: '2026-10-02', model_name: 'm1', total_tokens: Number.NaN, credited_cost: 1, request_count: 1 },
				{ bucket: '2026-10-03', model_name: 'm1', total_tokens: 0, credited_cost: 0, request_count: 0 },
			] });
			if (path.includes('/keys?')) return Promise.resolve({ keys: [] });
			if (path.includes('/models?')) return Promise.resolve({ models: [] });
			return Promise.resolve({ by_source: [] });
		});
		const { container } = render(ChatUsagePanel);
		const chart = await screen.findByRole('group', { name: '사용량 추이' });
		expect(screen.getByRole('heading', { level: 3, name: '사용량 추이' })).toBeTruthy();
		expect(container.querySelector('.rounded-lg.border')).toBeNull();
		expect(chart.querySelector('details')).toBeNull();
		await waitFor(() => expect(mocks.charts.at(-1)).toBeDefined());
		const spec = mocks.charts.at(-1);
		expect(spec?.data.map(row => row.m1 ?? null)).toEqual([50, null, 0]);
		const selectedRange = screen.getByRole('button', { name: '30d', pressed: true });
		expect(selectedRange.className).toContain('--color-surface-selected');
		const nextRange = screen.getByRole('button', { name: '24h', pressed: false });
		await fireEvent.click(nextRange);
		expect(selectedRange.getAttribute('aria-pressed')).toBe('false');
		await waitFor(() => expect(mocks.get.mock.calls.some(([path]) => String(path).includes('range=1d') && String(path).includes('group_by=model'))).toBe(true));
	});
	it('sorts model totals by descending token count', async () => {
		mocks.get.mockImplementation((path: string) => {
			if (path.includes('/timeseries?')) return Promise.resolve({ series: [] });
			if (path.includes('/models?')) return Promise.resolve({ models: [
				{ model_name: 'lower', total_tokens: 10, prompt_tokens: 8, completion_tokens: 2, credited_cost: 1, request_count: 1 },
				{ model_name: 'higher', total_tokens: 20, prompt_tokens: 15, completion_tokens: 5, credited_cost: 2, request_count: 2 },
			] });
			return Promise.resolve({ keys: [], by_source: [] });
		});
		render(ChatUsagePanel);
		await screen.findByText('higher');
		const high = screen.getByText('higher');
		const low = screen.getByText('lower');
		expect(high.compareDocumentPosition(low) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
	});

	it('does not present source-only legacy data as model usage', async () => {
		mocks.get.mockImplementation((path: string) => {
			if (path.includes('/timeseries?')) return Promise.resolve({ series: [
				{ bucket: '2026-10-01', source: 'web', total_tokens: 50, credited_cost: 1, request_count: 1 },
			] });
			if (path.includes('/models?')) return Promise.reject(new Error('endpoint unavailable'));
			return Promise.resolve({ keys: [], by_source: [] });
		});
		render(ChatUsagePanel);
		const unavailableText = '사용량 데이터를 불러올 수 없습니다. 잠시 후 다시 시도해 주세요.';
		await waitFor(() => expect(screen.getAllByText(unavailableText).length).toBeGreaterThanOrEqual(2));
	});

});
