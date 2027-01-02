import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import { tick } from 'svelte';
import { initLocale, intlLocale } from '$lib/i18n/runtime.svelte';
import { t } from '$lib/i18n/ns/instance';

vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_API_BASE: 'http://localhost:8000' } }));

const { mockGet } = vi.hoisted(() => ({ mockGet: vi.fn() }));
vi.mock('$lib/api/client', () => ({
	api: { get: mockGet, withExperience: () => ({ get: mockGet }) },
}));


vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'test-token', projectId: 'test-project', userId: 'test-user', isSystemAdmin: false }),
	isMockAuthActive: () => false,
	getMockupProfile: () => null,
	getAuthVerificationEpoch: () => 0,
	authReady: writable(true),
	projectSwitching: writable(false),
}));
vi.mock('$lib/stores/servicePermissions', () => ({
	observedProjectPermissions: writable({ loading: false, error: null, permissions: null }),
}));

vi.mock('$lib/utils/autoRefresh.svelte', () => ({
	createAutoRefresh: (_fn: unknown, _opts: unknown) => ({
		active: false,
		intervalSeconds: 30,
		intervalOptions: [15, 30, 60],
	}),
}));

import MetricsPanel from '../MetricsPanel.svelte';
import { auth } from '$lib/stores/auth';

// Fake series data
const FAKE_SERIES = [
	{ ts: 1700000000, value: 42.0 },
	{ ts: 1700000030, value: 45.0 },
];

const ALL_METRIC_KEYS = ['cpu', 'memory', 'disk_usage', 'network_rx', 'network_tx', 'disk_read', 'disk_write', 'gpu_util', 'gpu_mem', 'gpu_temp'];

interface BatchFixture {
	metrics: Record<string, { series: { ts: number; value: number | null }[]; error: string | null; source: string | null; unit: string; status: string; native_status: string | null }>;
}
function makeBatchResponse(series: { ts: number; value: number | null }[]): BatchFixture {
	const metrics: BatchFixture['metrics'] = {};
	for (const k of ALL_METRIC_KEYS) metrics[k] = { series, error: null, source: k.startsWith('gpu_') ? 'prometheus' : 'gnocchi', unit: k === 'gpu_temp' ? '°C' : k === 'disk_usage' ? '%' : k.startsWith('network_') || k.startsWith('disk_') ? 'B/s' : '%', status: series.length ? 'available' : 'not_collected', native_status: series.length ? 'available' : 'not_collected' };
	return { metrics };
}

function mockAllMetrics() {
	mockGet.mockResolvedValue(makeBatchResponse(FAKE_SERIES));
}

beforeEach(() => {
	vi.clearAllMocks();
	initLocale('ko');
	auth.update((state) => ({ ...state, token: 'test-token', projectId: 'test-project', userId: 'test-user', isSystemAdmin: false }));
});

describe('MetricsPanel', () => {
	it.each([false, true])('keeps chart boundaries only outside an existing section (embedded=%s)', async (embedded) => {
		mockAllMetrics();
		const { container } = render(MetricsPanel, { instanceId: 'inst-1', embedded });
		await screen.findByRole('group', { name: t('metrics.cpuUsage') });
		const charts = container.querySelectorAll('[data-instance-metric]');
		expect(charts.length).toBe(5);
		for (const chart of charts) {
			expect(chart.classList.contains('border')).toBe(!embedded);
			expect(chart.classList.contains('border-t')).toBe(embedded);
		}
	});

	it('renders native metrics for a projectless administrator without impersonating the target tenant', async () => {
		mockAllMetrics();
		auth.update(state => ({ ...state, projectId: null, isSystemAdmin: true }));
		render(MetricsPanel, { instanceId: 'foreign-vm', projectId: 'foreign-project', adminMode: true });
		await screen.findByRole('group', { name: t('metrics.cpuUsage') });
		expect(mockGet).toHaveBeenCalledWith('/api/v1/admin/instances/foreign-vm/metrics-summary?range=1h', 'test-token', undefined);
		expect(mockGet.mock.calls.some(([path, , project]) => path.startsWith('/api/v1/admin/instances/foreign-vm/metrics-batch?') && project === undefined)).toBe(true);
		expect(mockGet.mock.calls.every(([, , project]) => project !== 'foreign-project')).toBe(true);
	});
	it.each([false, true])('keeps direct Grafana absent from consumer instance charts (admin identity=%s)', async (isSystemAdmin) => {
		mockAllMetrics();
		auth.update(state => ({ ...state, isSystemAdmin }));
		render(MetricsPanel, { instanceId: 'inst-1' });
		await screen.findByRole('group', { name: t('metrics.cpuUsage') });
		expect(screen.queryByRole('button', { name: 'Grafana' })).toBeNull();
		expect(mockGet.mock.calls.every(([path]) => path.startsWith('/api/v1/instances/inst-1/metrics-'))).toBe(true);
	});

	it('retains Grafana only in explicit administrator mode and closes it on authority loss', async () => {
		mockAllMetrics();
		auth.update(state => ({ ...state, isSystemAdmin: true }));
		render(MetricsPanel, { instanceId: 'inst-1', adminMode: true });
		await fireEvent.click(await screen.findByRole('button', { name: 'Grafana' }));
		await waitFor(() => expect(mockGet.mock.calls.some(([path]) => path === '/api/v1/grafana/dashboards')).toBe(true));
		auth.update(state => ({ ...state, isSystemAdmin: false }));
		await screen.findByRole('group', { name: t('metrics.cpuUsage') });
		expect(screen.queryByRole('button', { name: 'Grafana' })).toBeNull();
	});
	it('uses explicit admin metrics paths while preserving caller-native telemetry project', async () => {
		mockAllMetrics();
		render(MetricsPanel, { instanceId: 'foreign-vm', projectId: 'foreign-project', adminMode: true });
		await waitFor(() => expect(mockGet.mock.calls.some(([path]) => path.startsWith('/api/v1/admin/instances/foreign-vm/metrics-batch?'))).toBe(true));
		expect(mockGet).toHaveBeenCalledWith('/api/v1/admin/instances/foreign-vm/metrics-summary?range=1h', 'test-token', 'test-project');
		expect(mockGet.mock.calls.every(([path, , project]) => path.startsWith('/api/v1/admin/') && project === 'test-project')).toBe(true);
	});
	it('renders 5 base charts for non-GPU instance', async () => {
		mockAllMetrics();

		render(MetricsPanel, { props: { instanceId: 'inst-1', isGpu: false } });

		expect(await screen.findByRole('group', { name: t('metrics.cpuUsage') })).toBeTruthy();
		expect(await screen.findByRole('group', { name: t('metrics.memoryUsage') })).toBeTruthy();
		expect(await screen.findByRole('group', { name: t('metrics.diskUsage') })).toBeTruthy();
		expect(await screen.findByRole('group', { name: t('metrics.networkIo') })).toBeTruthy();
		expect(await screen.findByRole('group', { name: t('metrics.diskIo') })).toBeTruthy();
	});

	it('renders and requests temperature telemetry for GPU instances', async () => {
		mockAllMetrics();

		const { container } = render(MetricsPanel, { props: { instanceId: 'inst-gpu', isGpu: true } });

		expect(await screen.findByRole('group', { name: t('metrics.gpuTemperature') })).toBeTruthy();
		expect(await screen.findByRole('group', { name: t('metrics.gpuUsage') })).toBeTruthy();
		expect(await screen.findByRole('group', { name: t('metrics.gpuMemory') })).toBeTruthy();
		expect(container.querySelectorAll('[data-instance-metric]')).toHaveLength(8);
		expect(mockGet.mock.calls.some(([path]) =>
			typeof path === 'string' && path.includes('metrics-batch?') && path.includes('gpu_temp'),
		)).toBe(true);
	});

	it('requests guest root filesystem usage as its own percentage metric', async () => {
		mockAllMetrics();
		render(MetricsPanel, { props: { instanceId: 'inst-1' } });

		await screen.findByRole('group', { name: t('metrics.diskUsage') });
		expect(mockGet.mock.calls.some(([path]) =>
			typeof path === 'string' && path.includes('metrics-batch?') && path.includes('disk_usage'),
		)).toBe(true);
	});

	it('shows empty state when series is empty', async () => {
		mockGet.mockResolvedValue(makeBatchResponse([]));

		render(MetricsPanel, { props: { instanceId: 'inst-1', isGpu: false } });

		const msgs = await screen.findAllByText(/메트릭 없음/);
		expect(msgs.length).toBeGreaterThan(0);
	});

	it('shows error message on API failure', async () => {
		mockGet.mockRejectedValue(new Error('503 Prometheus 연결 불가'));

		render(MetricsPanel, { props: { instanceId: 'inst-1', isGpu: false } });

		const errs = await screen.findAllByText(/Prometheus/);
		expect(errs.length).toBeGreaterThan(0);
	});

	it('range toggle buttons are rendered including 7d', async () => {
		mockAllMetrics();

		render(MetricsPanel, { props: { instanceId: 'inst-1', isGpu: false } });

		expect(await screen.findByText('15분')).toBeTruthy();
		expect(screen.getByText('1시간')).toBeTruthy();
		expect(screen.getByText('6시간')).toBeTruthy();
		expect(screen.getByText('24시간')).toBeTruthy();
		expect(screen.getByText('7일')).toBeTruthy();
	});

	it('shows min/avg/max stats row when summary data is available', async () => {
		mockGet.mockImplementation((url: string) => {
			if (url.includes('metrics-summary')) {
				return Promise.resolve({
					monitoring_available: true,
					stats: {
						cpu: { min: 1.0, avg: 4.5, max: 31.0 },
						memory: { min: 10.0, avg: 15.0, max: 22.0 },
						disk_read: { min: 0, avg: 1024, max: 5000 },
						disk_write: { min: 0, avg: 512, max: 3000 },
					},
					recommendation: null,
				});
			}
			return Promise.resolve(makeBatchResponse(FAKE_SERIES));
		});

		render(MetricsPanel, { props: { instanceId: 'inst-1', isGpu: false } });

		// 차트 카드 하단 통계 행의 "최소" 레이블이 렌더되어야 함
		const minLabels = await screen.findAllByText(/최소/);
		expect(minLabels.length).toBeGreaterThan(0);

		const avgLabels = await screen.findAllByText(/평균/);
		expect(avgLabels.length).toBeGreaterThan(0);
	});

	it('clicking a range button triggers reload', async () => {
		mockAllMetrics();

		render(MetricsPanel, { props: { instanceId: 'inst-1', isGpu: false } });

		await screen.findByRole('group', { name: t('metrics.cpuUsage') });
		const callsBefore = mockGet.mock.calls.length;

		fireEvent.click(screen.getByText('6시간'));

		// after range change, API is called again with new range
		await screen.findByRole('group', { name: t('metrics.cpuUsage') });
		expect(mockGet.mock.calls.length).toBeGreaterThan(callsBefore);
		const urls: string[] = mockGet.mock.calls.map((c: unknown[]) => c[0] as string);
		expect(urls.some(u => u.includes('range=6h'))).toBe(true);
	});


	it('keeps the last chart range while the next chart is blocked and publishes the new summary', async () => {
		const nextSeries = Promise.withResolvers<BatchFixture>();
		mockGet.mockImplementation((url: string) => {
			if (url.includes('metrics-summary')) {
				const value = url.includes('range=6h') ? 12.5 : 14.5;
				return Promise.resolve({ monitoring_available: true, stats: { cpu: { min: value, avg: value, max: value, unit: '%' } } });
			}
			return url.includes('range=6h') ? nextSeries.promise : Promise.resolve(makeBatchResponse(FAKE_SERIES));
		});
		render(MetricsPanel, { instanceId: 'inst-1' });
		const chart = await screen.findByRole('group', { name: t('metrics.cpuUsage') });
		await fireEvent.click(screen.getByRole('button', { name: '6시간' }));
		await within(metricCard('cpu')).findAllByText('12.5%');
		expect(screen.getByRole('group', { name: t('metrics.cpuUsage') })).toBe(chart);
		expect(screen.getAllByText(/· 1시간/).length).toBeGreaterThan(0);
		nextSeries.resolve(makeBatchResponse([{ ts: 1700000000, value: 29.5 }]));
		await within(metricCard('cpu')).findByText('29.5%');
		expect(screen.queryByText(/· 1시간/)).toBeNull();
	});

	function metricCard(key: string): HTMLElement {
		const card = document.querySelector<HTMLElement>(`[data-instance-metric="${key}"]`);
		if (!card) throw new Error(`metric card ${key} not rendered`);
		return card;
	}

	it('formats the latest byte-rate sample in the metric header', async () => {
		const batch = makeBatchResponse(FAKE_SERIES);
		batch.metrics.network_rx.series = [
			{ ts: 1700000000, value: 1024 },
			{ ts: 1700000060, value: null },
			{ ts: 1700000090, value: 2048 },
		];
		mockGet.mockResolvedValue(batch);
		render(MetricsPanel, { props: { instanceId: 'inst-1' } });
		await screen.findByRole('group', { name: '네트워크 I/O' });
		expect(within(metricCard('network_rx')).getAllByText('2.0KB/s').length).toBeGreaterThan(0);
		expect(metricCard('network_rx').querySelector('details')).toBeNull();
	});

	it('shows native zero and capacity units without source or collection-status text', async () => {
		const batch = makeBatchResponse([{ ts: 1700000000, value: 0 }]);
		batch.metrics.memory = { series: [], error: null, source: 'gnocchi', unit: '%', status: 'not_collected', native_status: 'not_collected' };
		batch.metrics.disk_read = { ...batch.metrics.disk_read, source: 'libvirt', native_status: 'forbidden' };
		batch.metrics.memory_resident = { ...batch.metrics.cpu, series: [{ ts: 1700000000, value: 512 }], unit: 'MiB' };
		batch.metrics.disk_allocation = {
			...batch.metrics.cpu,
			series: [
				{ ts: 1700000060, value: 1073741561856 },
				{ ts: 1700000090, value: null },
				{ ts: 1700000120, value: -1 },
				{ ts: 1700000150, value: Infinity },
				{ ts: 1700000000, value: 8192 },
			],
			unit: 'B',
			status: 'partial',
		};
		mockGet.mockImplementation((url: string) => Promise.resolve(url.includes('metrics-summary') ? {
			monitoring_available: true,
			stats: { disk_allocation: { min: 8192, avg: 32768, max: 1073741561856 } },
		} : batch));
		render(MetricsPanel, { props: { instanceId: 'inst-1' } });
		await screen.findByRole('group', { name: t('metrics.cpuUsage') });
		expect(within(metricCard('cpu')).getAllByText('0.0%').length).toBeGreaterThan(0);
		expect(screen.queryByRole('group', { name: t('metrics.memoryUsage') })).toBeNull();
		expect(screen.queryByText(/gnocchi|libvirt|Exporter|Gnocchi:/i)).toBeNull();
		expect(screen.queryByText(t('metrics.status', { status: 'available' }))).toBeNull();
		expect(document.querySelector('details')).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: t('metrics.nativeMeasurements') }));
		await screen.findByRole('group', { name: t('metrics.memoryResident') });
		expect(within(metricCard('memory_resident')).getAllByText('512.0 MiB').length).toBeGreaterThan(0);
		const disk = metricCard('disk_allocation');
		expect(within(disk).getByText('1,000 GiB')).toBeTruthy();
		expect(within(disk).getByText(t('metrics.status', { status: 'partial' }))).toBeTruthy();
		expect(within(disk).queryByRole('group')).toBeNull();
		expect(disk.querySelector('svg, details, strong')).toBeNull();
	});

	it.each([
		{ value: 0, status: 'available', error: null },
		{ value: null, status: 'not_collected', error: 'prometheus_unavailable' },
		{ value: null, status: 'unavailable', error: 'telemetry unavailable' },
	])('keeps disk allocation loading and $status states distinct', async ({ value, status, error }) => {
		const response = Promise.withResolvers<BatchFixture>();
		mockGet.mockImplementation((url: string) => url.includes('metrics-summary')
			? Promise.resolve({ monitoring_available: false, stats: {} })
			: response.promise);
		render(MetricsPanel, { props: { instanceId: 'inst-1' } });
		await fireEvent.click(await screen.findByRole('button', { name: t('metrics.nativeMeasurements') }));
		const disk = within(metricCard('disk_allocation'));
		expect(disk.getByText(t('metrics.loading'))).toBeTruthy();

		const batch = makeBatchResponse(FAKE_SERIES);
		batch.metrics.disk_allocation = { ...batch.metrics.cpu, series: [{ ts: 1700000000, value }], unit: 'B', status, error };
		response.resolve(batch);
		const expected = status === 'available' ? '0 B' : status === 'not_collected' ? t('metrics.empty') : error!;
		expect(await disk.findByText(expected)).toBeTruthy();
		expect(disk.queryByText(t('metrics.loading'))).toBeNull();
		if (value === null) expect(disk.queryByText('0 B')).toBeNull();
	});

	it('warns only when a measurement covers part of the range', async () => {
		const batch = makeBatchResponse([{ ts: 1700000000, value: 12 }]);
		batch.metrics.cpu.status = 'partial';
		mockGet.mockImplementation((url: string) => Promise.resolve(url.includes('metrics-summary') ? { monitoring_available: true, stats: {} } : batch));
		render(MetricsPanel, { props: { instanceId: 'inst-1' } });
		await screen.findByRole('group', { name: t('metrics.cpuUsage') });
		const cpu = metricCard('cpu');
		expect(within(cpu).getByText(t('metrics.status', { status: 'partial' }))).toBeTruthy();
		expect(within(metricCard('memory')).queryByText(t('metrics.status', { status: 'partial' }))).toBeNull();
	});

	it('keeps a readable empty native meter uncollected when fallback monitoring is offline', async () => {
		const batch = makeBatchResponse([]);
		batch.metrics.memory.error = 'prometheus_unavailable';
		mockGet.mockResolvedValue(batch);
		render(MetricsPanel, { props: { instanceId: 'inst-1' } });
		expect(await screen.findAllByText(t('metrics.empty'))).not.toHaveLength(0);
		expect(screen.queryByText('prometheus_unavailable')).toBeNull();
		expect(screen.getAllByText(t('metrics.empty')).length).toBeGreaterThan(0);
	});

	it.each(['instance', 'project', 'identity', 'token', 'projectAba', 'range'] as const)('discards late chart and summary after %s context changes', async (context) => {
		const oldBatch = Promise.withResolvers<BatchFixture>();
		const oldSummary = Promise.withResolvers<unknown>();
		let previous = true;
		const current = makeBatchResponse([{ ts: 1700000000, value: 22.7 }]);
		mockGet.mockImplementation((url: string) => {
			if (previous) return url.includes('metrics-summary') ? oldSummary.promise : oldBatch.promise;
			return Promise.resolve(url.includes('metrics-summary') ? { monitoring_available: true, stats: {} } : current);
		});
		const view = render(MetricsPanel, { props: { instanceId: 'inst-1' } });
		await waitFor(() => expect(mockGet).toHaveBeenCalledTimes(2));
		previous = false;
		if (context === 'instance') await view.rerender({ instanceId: 'inst-2' });
		else if (context === 'range') await fireEvent.click(screen.getByText('6시간'));
		else if (context === 'token') auth.update((state) => ({ ...state, token: 'new-token' }));
		else if (context === 'projectAba') {
			auth.update((state) => ({ ...state, projectId: 'project-b' }));
			auth.update((state) => ({ ...state, projectId: 'test-project' }));
		}
		else auth.update((state) => ({ ...state, ...(context === 'project' ? { projectId: 'project-b' } : { userId: 'user-b' }) }));
		expect((await screen.findAllByText('22.7%')).length).toBeGreaterThan(0);
		const stale = makeBatchResponse([{ ts: 1700000000, value: 91.3 }]);
		oldBatch.resolve(stale);
		oldSummary.resolve({ monitoring_available: true, stats: { cpu: { min: 91.3, avg: 91.3, max: 91.3, source: 'old-private-summary', unit: '%' } } });
		await tick();
		await tick();
		expect(screen.queryByText('91.3%')).toBeNull();
		expect(screen.getAllByText('22.7%').length).toBeGreaterThan(0);
	});
});
