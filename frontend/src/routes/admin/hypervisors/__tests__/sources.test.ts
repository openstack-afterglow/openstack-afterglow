import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import type * as Reactivity from 'svelte/reactivity';
import type { HostHealthSnapshot, MonitoredHost } from '$lib/types/hostHealth';

const viewport = vi.hoisted(() => ({ desktop: true }));
vi.mock('svelte/reactivity', async importOriginal => {
	const original = await importOriginal<typeof Reactivity>();
	return { ...original, MediaQuery: class { get current() { return viewport.desktop; } } };
});
const { get, refresh } = vi.hoisted(() => ({ get: vi.fn(), refresh: {} as Record<string, () => unknown> }));
vi.mock('$lib/api/client', () => ({ api: { get, post: vi.fn(), put: vi.fn() } }));
vi.mock('$lib/stores/auth', () => ({ auth: writable({}), authReady: writable(true), projectSwitching: writable(false) }));
vi.mock('$lib/utils/autoRefresh.svelte', () => ({
	createAutoRefresh: (callback: () => unknown, options: { storageKey: string }) => {
		refresh[options.storageKey] = callback;
		return { active: true, intervalSeconds: 30, intervalOptions: [15, 30, 60] };
	},
}));
import type { HostSensorsResponse } from '$lib/types/hostSensors';
import { auth } from '$lib/stores/auth';
import { t } from '$lib/i18n/ns/admin-compute';
import HostMetricCell from '$lib/components/admin/hypervisors/HostMetricCell.svelte';
import { unbrokenTail } from '$lib/components/admin/hypervisors/hostSensors';
import { continuousMetricTail } from '$lib/types/hostHealth';
import Page from '../+page.svelte';

const NOVA = '/api/v1/admin/hypervisors';
const GPU = '/api/v1/admin/gpu-hosts';
const HEALTH = '/api/v1/admin/host-health';
const SENSORS = '/api/v1/admin/host-sensors';
const admin = (userId = 'user-a', isSystemAdmin = true) => auth.set({ token: 'session', userId, projectId: 'project-a', isSystemAdmin } as never);

function nova(id: string, name: string, service = name) {
	return {
		id, name, service_host: service, host_ip: null, collected_at: new Date().toISOString(), state: 'up', status: 'enabled',
		vcpus: 16, vcpus_used: 48, vcpus_allowed: 64, memory_size_mb: 65536, memory_used_mb: 32768, memory_allowed_mb: 65536,
		local_disk_gb: 100, local_disk_used_gb: 20, running_vms: 7, cpu_model: 'EPYC',
	};
}
function measured(name: string, role: MonitoredHost['role'] = 'compute', cpu = 25): MonitoredHost {
	const at = new Date().toISOString();
	const metric = (value: number, unit: '%' | 'B/s' = '%') => ({ value, unit, series: [{ ts: 100, value: value - 10 }, { ts: 110, value }] });
	return {
		id: `${role}:${name}`, name, role, address: '10.0.0.10',
		reachability: { status: 'up', checked_at: at, latency_ms: 2.5, error: null },
		heartbeat: role === 'storage' ? { status: 'unknown', updated_at: null, source: null } : { status: 'up', updated_at: at, source: 'nova-compute' },
		metrics: { cpu: metric(cpu), memory: metric(51), disk: metric(75), network_rx: metric(1024, 'B/s'), network_tx: metric(2048, 'B/s') },
		metrics_error: null, interfaces: null, interfaces_omitted: null,
	};
}
const health = (hosts = [measured('compute-1'), measured('control-1', 'controller', 11), measured('store-1', 'storage', 12)], over: Partial<HostHealthSnapshot> = {}): HostHealthSnapshot =>
	({ enabled: true, interval_seconds: 10, collected_at: new Date().toISOString(), stale: false, error: null, hosts, ...over });
const gpus = (over = {}) => ({
	collected_at: new Date().toISOString(), unread_hosts: [], hosts: [], summary: {}, gpu_types: [{ device_name: 'A10', vendor: 'NVIDIA', total: 8, used: 6 }],
	aggregated_hosts: [{ name: 'compute-1.example', gpus: [], gpu_groups: [{ device_name: 'A10', vendor_name: 'NVIDIA', total: 8, used: 6 }], gpu_total: 8, gpu_used: 6 }], ...over,
});
/** compute-1 owns 6 of its 8 GPUs: one is measured, five are in two servers without data. */
const line = (...values: (number | null)[]) => values.map((value, index) => ({ ts: 60 * index, value }));
const sensors = (over: Partial<HostSensorsResponse> = {}): HostSensorsResponse => ({
	collected_at: new Date().toISOString(), range_seconds: 3600, step_seconds: 60, sources: { temperature: true, gpu: true, instances: true },
	hosts: [
		{
			address: '10.0.0.99', name: 'compute-1', cpu: { value: 61, packages: 2, series: line(58, 60, 61) },
			sensors: [
				{ chip: 'coretemp', chip_id: 'platform_coretemp_0', sensor: 'temp1', label: 'Package id 0', value: 61, cpu_package: true },
				{ chip: 'nvme', chip_id: 'nvme_nvme0', sensor: 'temp1', label: 'Composite', value: 43, cpu_package: false },
				{ chip: 'asus', chip_id: 'asus', sensor: 'temp3', label: null, value: null, cpu_package: false },
			],
		},
		{ address: '10.0.0.98', name: 'control-1', cpu: null, sensors: [{ chip: 'acpitz', chip_id: 'acpitz', sensor: 'temp1', label: null, value: 28, cpu_package: false }] },
	],
	guests: [
		{ id: 'vm-a', name: 'train-a', host: 'compute-1.example', status: 'ACTIVE', gpu_count: 1, reason: null, gpus: [{ index: '0', model: 'NVIDIA A10', temperature: 72, utilization: 0, temperature_series: line(70, 72), utilization_series: line(5, 0) }] },
		{ id: 'vm-b', name: 'train-b', host: 'compute-1.example', status: 'ACTIVE', gpu_count: 4, reason: 'no_collector', gpus: [] },
		{ id: 'vm-c', name: 'elsewhere', host: 'compute-2', status: 'ACTIVE', gpu_count: 1, reason: 'stopped', gpus: [] },
	], ...over,
});
const answers: Record<string, () => unknown> = {};
const never = () => new Promise(() => {});
const fail = () => Promise.reject(new Error('unavailable'));

const rowOf = (name: string) => document.querySelector<HTMLElement>(`tr[data-host="${name}"]`);
const row = (name: string) => { const found = rowOf(name); if (!found) throw new Error(`no row ${name}`); return found; };
const cell = (name: string, index: number) => row(name).querySelectorAll('td')[index].textContent!.replace(/\s+/g, ' ').trim();
const source = (key: string) => document.querySelector(`[data-source="${key}"]`)?.getAttribute('data-state');
const names = () => [...document.querySelectorAll('tr[data-host]')].map((item) => item.getAttribute('data-host'));
const [NAME, STATE, VMS, VCPU, RAM, GPUS, CPU] = [0, 1, 2, 3, 4, 5, 6];
const measuredArrives = () => waitFor(() => expect(cell('compute-1.example', CPU)).toContain('25%'));

beforeEach(() => {
	localStorage.clear();
	viewport.desktop = true;
	Object.assign(answers, { [NOVA]: () => [nova('hv-1', 'compute-1.example', 'compute-1')], [GPU]: () => gpus(), [HEALTH]: () => health(), [SENSORS]: () => sensors() });
	get.mockReset();
	get.mockImplementation(async (path: string) => answers[path]());
	admin();
	Element.prototype.animate = vi.fn().mockReturnValue({ finished: Promise.resolve(), cancel: vi.fn(), play: vi.fn() });
	window.matchMedia = vi.fn().mockImplementation((query: string) => ({ matches: true, media: query, addListener: vi.fn(), removeListener: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn() }));
});
afterEach(cleanup);

describe('one host table from two sources', () => {
	it('shows allocation and measurement of one host in one row and keeps control and storage nodes', async () => {
		render(Page);
		await measuredArrives();
		expect(names()).toEqual(['compute-1.example', 'control-1', 'store-1']);
		expect(cell('compute-1.example', VCPU)).toContain('48 / 64');
		expect(cell('compute-1.example', RAM)).toContain('32 / 64 GiB');
		expect(cell('compute-1.example', GPUS)).toContain('6 / 8');
		expect(cell('store-1', VCPU)).toBe(t('hostTable.notApplicable'));
		expect(cell('store-1', STATE)).toContain(t('hostTable.notReported'));
		expect(screen.getAllByText(/마지막 수집/)).toHaveLength(1);
		expect(screen.getAllByRole('button', { name: '지금 새로고침' })).toHaveLength(1);
		for (const label of ['vCPU 할당', 'RAM 할당', 'GPU 할당', 'CPU 실측', '메모리 실측', '파일시스템 실측']) expect(screen.getByRole('columnheader', { name: new RegExp(label) })).toBeTruthy();
		expect(screen.getByRole('link', { name: t('hostHealth.topology') }).getAttribute('href')).toBe('/admin/infrastructure-topology');
		expect(screen.getAllByText(t('hostHealth.evidence')).length).toBeGreaterThan(0);
	});

	it('shows allocation at once and marks only the measured cells as loading', async () => {
		answers[HEALTH] = never;
		render(Page);
		await waitFor(() => expect(cell('compute-1.example', VCPU)).toContain('48 / 64'));
		expect(cell('compute-1.example', CPU)).toBe(t('hostTable.pendingObservation'));
		expect(source('allocation')).toBe('current');
		expect(source('observation')).toBe('loading');
	});

	it('shows measurements at once and marks only the allocated cells as loading', async () => {
		answers[NOVA] = never;
		answers[GPU] = never;
		render(Page);
		await waitFor(() => expect(cell('compute-1', CPU)).toContain('25%'));
		for (const index of [VMS, VCPU, RAM, GPUS]) expect(cell('compute-1', index)).toBe(t('hostTable.pendingAllocation'));
		expect(names()).toEqual(['compute-1', 'control-1', 'store-1']);
	});

	it('holds the remembered number of rows from the first paint until both sources answer', async () => {
		localStorage.setItem('admin-hypervisors.hostCount', '3');
		let answer!: (value: unknown) => void;
		answers[NOVA] = () => new Promise((resolve) => { answer = resolve; });
		answers[HEALTH] = never;
		render(Page);
		const count = () => document.querySelectorAll('tbody tr.host-row').length;
		expect(count()).toBe(3);
		await waitFor(() => expect(answer).toBeTypeOf('function'));
		const held = [...document.querySelectorAll('[data-host-placeholder]')];
		answer([nova('hv-1', 'compute-1.example', 'compute-1')]);
		await waitFor(() => expect(rowOf('compute-1.example')).toBeTruthy());
		expect(count()).toBe(3);
		// The host takes the first place; the places below it are the same elements, so they do not move.
		expect([...document.querySelectorAll('[data-host-placeholder]')]).toEqual(held.slice(1));
	});
});

describe('a source that fails or stops updating', () => {
	it('names a failed allocation source without inventing zero or hiding measured hosts', async () => {
		answers[NOVA] = fail;
		answers[GPU] = fail;
		render(Page);
		await waitFor(() => expect(source('allocation')).toBe('failed'));
		await waitFor(() => expect(cell('compute-1', CPU)).toContain('25%'));
		for (const index of [VMS, VCPU, RAM, GPUS]) expect(cell('compute-1', index)).toBe(t('hostTable.sourceState.failed'));
		expect(source('gpu')).toBe('failed');
		expect(screen.getByText(t('hostTable.gpuFailed'))).toBeTruthy();
		expect(screen.queryByText(t('hostTable.gap.notAllocated'))).toBeNull();
	});

	it('keeps the last allocation marked as previous when a refresh fails', async () => {
		render(Page);
		await measuredArrives();
		answers[NOVA] = fail;
		await refresh['admin-hypervisors']();
		await waitFor(() => expect(source('allocation')).toBe('failed'));
		expect(cell('compute-1.example', VCPU)).toMatch(/48 \/ 64.*이전 값/);
		expect(cell('compute-1.example', STATE)).toContain('이전 정상');
	});

	it('hides measured values and healthy signals after a failed poll but keeps the host', async () => {
		render(Page);
		await measuredArrives();
		answers[HEALTH] = fail;
		await refresh['admin-host-health']();
		await waitFor(() => expect(source('observation')).toBe('failed'));
		expect(screen.getByText(t('hostHealth.loadFailed'))).toBeTruthy();
		expect(names()).toEqual(['compute-1.example', 'control-1', 'store-1']);
		expect(cell('compute-1.example', CPU)).toBe(t('hostTable.overall.unknown'));
		expect(cell('compute-1.example', STATE)).not.toContain(t('hostTable.signal.node.up'));
		expect(cell('compute-1.example', VCPU)).toContain('48 / 64');
	});

	it.each([
		['the collector marks it stale', () => health(undefined, { stale: true })],
		['its time is older than 30 seconds', () => health(undefined, { collected_at: new Date(Date.now() - 45_000).toISOString() })],
	])('treats a snapshot as unverified when %s', async (_, answer) => {
		answers[HEALTH] = answer;
		render(Page);
		await waitFor(() => expect(source('observation')).toBe('stale'));
		await waitFor(() => expect(rowOf('compute-1.example')).toBeTruthy());
		expect(screen.queryByText('25%')).toBeNull();
		expect(cell('compute-1.example', STATE)).not.toContain(t('hostTable.signal.service.up'));
		expect(screen.getByText(t('hostHealth.stale'))).toBeTruthy();
	});

	it('marks an allocation read older than five minutes', async () => {
		answers[NOVA] = () => [{ ...nova('hv-1', 'compute-1.example', 'compute-1'), collected_at: new Date(Date.now() - 6 * 60_000).toISOString() }];
		render(Page);
		await waitFor(() => expect(source('allocation')).toBe('stale'));
		expect(screen.getByText(t('hostTable.allocationStale'))).toBeTruthy();
	});

	it('does not count GPUs of a host Placement could not read as none', async () => {
		answers[GPU] = () => gpus({ unread_hosts: ['compute-1.example'], aggregated_hosts: [], gpu_types: [] });
		render(Page);
		await waitFor(() => expect(source('gpu')).toBe('partial'));
		expect(cell('compute-1.example', GPUS)).toBe(t('hostTable.sourceState.failed'));
		expect(screen.queryByText(t('hostTable.gpuNone'))).toBeNull();
	});

	it('never reads "no hypervisors" out of two failures', async () => {
		answers[NOVA] = fail;
		answers[HEALTH] = fail;
		render(Page);
		await waitFor(() => expect(screen.getAllByText(t('hostTable.emptyUnverified')).length).toBeGreaterThan(0));
		expect(screen.queryByText(t('hypervisors.page.empty'))).toBeNull();
	});

	it('explains a host that only one source knows', async () => {
		answers[NOVA] = () => [nova('hv-1', 'compute-1'), nova('hv-2', 'compute-2')];
		answers[HEALTH] = () => health([measured('compute-1'), measured('compute-9')]);
		render(Page);
		await waitFor(() => expect(cell('compute-9', NAME)).toContain(t('hostTable.gap.notAllocated')));
		expect(cell('compute-2', NAME)).toContain(t('hostTable.gap.notObserved'));
		expect(cell('compute-2', CPU)).toBe(t('hostTable.gap.notObserved'));
		await fireEvent.click(within(row('compute-9')).getByRole('button', { expanded: false }));
		expect(screen.getByText(t('hostTable.gapHelp.notAllocated'))).toBeTruthy();
	});
});

describe('temperatures and GPU readings', () => {
	const [CPU_TEMPERATURE, GPU_LOAD] = [9, 10];
	const expand = (name: string) => fireEvent.click(within(row(name)).getByRole('button', { expanded: false }));
	const section = (key: 'temperature' | 'gpu') => screen.getByRole('region', { name: t(`hostSensors.section.${key}`) }).textContent!.replace(/\s+/g, ' ');

	it('shows the CPU package headline and the GPUs of the servers on that host', async () => {
		render(Page);
		await waitFor(() => expect(cell('compute-1.example', CPU_TEMPERATURE)).toBe('61°C'));
		// Zero utilization is a reading; the GPUs without data only lower the measured count.
		expect(cell('compute-1.example', GPU_LOAD)).toBe(`72°C 0% ${t('hostSensors.measured', { measured: 1, total: 6 })}`);
		expect(cell('control-1', CPU_TEMPERATURE)).toBe(t('hostSensors.noCpuSensor'));
		expect(cell('control-1', GPU_LOAD)).toBe(t('hostTable.notApplicable'));
		expect(cell('store-1', CPU_TEMPERATURE)).toBe(t('hostSensors.noExporter'));
		expect(source('sensors')).toBe('current');
	});

	it('accounts for every GPU in the opened row', async () => {
		render(Page);
		await waitFor(() => expect(cell('compute-1.example', CPU_TEMPERATURE)).toBe('61°C'));
		await expand('compute-1.example');
		expect(section('temperature')).toMatch(/61°C.*58°C.*nvme Composite 43°C.*asus temp3 측정 없음/);
		const gpu = section('gpu');
		expect(gpu).toMatch(/train-aGPU 0 · NVIDIA A10.*72°C.*0%/);
		expect(gpu).toContain(`train-b${t('hostSensors.noDataCount', { count: 4 })} · ${t('hostSensors.reason.no_collector')}`);
		expect(gpu).toContain(`${t('hostSensors.noDataCount', { count: 1 })} · ${t('hostSensors.unattributed')}`);
		expect(gpu).toContain(`${t('hostSensors.idleCount', { count: 2 })} · A10 2`);
		expect(gpu).toContain(t('hostSensors.idleHelp'));
		expect(gpu).not.toContain('elsewhere');
	});

	it('explains allocated GPUs without data and free GPUs in the table', async () => {
		const all = sensors();
		answers[SENSORS] = () => sensors({ guests: [all.guests[1]] });
		render(Page);
		await waitFor(() => expect(cell('compute-1.example', GPU_LOAD)).toBe(`${t('hostSensors.noData')}${t('hostSensors.reason.no_collector')}`));
		answers[SENSORS] = () => sensors({ guests: [] });
		answers[GPU] = () => gpus({ aggregated_hosts: [{ name: 'compute-1.example', gpus: [], gpu_groups: [], gpu_total: 8, gpu_used: 0 }] });
		await refresh['admin-hypervisors']();
		await waitFor(() => expect(cell('compute-1.example', GPU_LOAD)).toBe(t('hostSensors.idle')));
	});

	it('keeps temperatures when only the GPU read failed', async () => {
		answers[SENSORS] = () => sensors({ sources: { temperature: true, gpu: false, instances: true } });
		render(Page);
		await waitFor(() => expect(source('sensors')).toBe('partial'));
		await waitFor(() => expect(cell('compute-1.example', CPU_TEMPERATURE)).toBe('61°C'));
		expect(cell('compute-1.example', GPU_LOAD)).toBe(t('hostTable.sourceState.failed'));
	});

	it.each([
		['failed', fail],
		['stale', () => sensors({ collected_at: new Date(Date.now() - 6 * 60_000).toISOString() })],
	] as const)('hides readings of a %s source', async (state, answer) => {
		answers[SENSORS] = answer;
		render(Page);
		await waitFor(() => expect(source('sensors')).toBe(state));
		await waitFor(() => expect(cell('compute-1.example', CPU_TEMPERATURE)).toBe(t(`hostTable.sourceState.${state}`)));
		expect(cell('compute-1.example', GPU_LOAD)).toBe(t(`hostTable.sourceState.${state}`));
		expect(screen.queryByText('61°C')).toBeNull();
	});

	it('draws only the samples after the last gap', () => {
		expect(unbrokenTail(line(50, 51, null, 53, 54))).toEqual([53, 54]);
		expect(unbrokenTail(line(50, null))).toEqual([]);
	});
});

describe('refreshing, filtering and details', () => {
	it('keeps an open row and its element through refreshes of both sources', async () => {
		render(Page);
		await measuredArrives();
		const element = row('compute-1.example');
		await fireEvent.click(within(element).getByRole('button', { expanded: false }));
		expect(screen.getAllByText('최소 15% · 최대 25%').length).toBeGreaterThan(0);
		answers[HEALTH] = () => health([measured('compute-1', 'compute', 30)]);
		await Promise.all([refresh['admin-hypervisors'](), refresh['admin-host-health']()]);
		await waitFor(() => expect(cell('compute-1.example', CPU)).toContain('30%'));
		expect(row('compute-1.example')).toBe(element);
		expect(within(element).getByRole('button', { expanded: true })).toBeTruthy();
		expect(screen.getAllByText('최소 20% · 최대 30%').length).toBeGreaterThan(0);
	});

	it('keeps a row open when the slower source renames the host', async () => {
		let answer!: (value: unknown) => void;
		answers[NOVA] = () => new Promise((resolve) => { answer = resolve; });
		render(Page);
		await waitFor(() => expect(cell('compute-1', CPU)).toContain('25%'));
		await fireEvent.click(within(row('compute-1')).getByRole('button', { expanded: false }));
		answer([nova('hv-1', 'compute-1.example', 'compute-1')]);
		await waitFor(() => expect(rowOf('compute-1.example')).toBeTruthy());
		expect(within(row('compute-1.example')).getByRole('button', { expanded: true })).toBeTruthy();
	});

	it('reads every source again with the one refresh button', async () => {
		render(Page);
		await measuredArrives();
		get.mockClear();
		await fireEvent.click(screen.getByRole('button', { name: '지금 새로고침' }));
		await waitFor(() => expect(get.mock.calls.map(([path]) => path).toSorted()).toEqual([GPU, HEALTH, SENSORS, '/api/v1/admin/host-providers', NOVA].toSorted()));
		for (const call of get.mock.calls) expect(call[3]).toEqual({ refresh: true });
	});

	it('filters by role, including nodes without an allocation', async () => {
		render(Page);
		await measuredArrives();
		await fireEvent.click(within(screen.getByRole('table')).getByRole('button', { name: /역할/ }));
		for (const role of [/컴퓨트 노드/, /컨트롤 노드/]) await fireEvent.click(await screen.findByRole('checkbox', { name: role }));
		await waitFor(() => expect(names()).toEqual(['compute-1.example', 'control-1']));
	});

	it('discards an old answer and removes the inventory when the owner or role changes', async () => {
		let old!: (value: unknown) => void;
		answers[HEALTH] = () => new Promise((resolve) => { old = resolve; });
		answers[NOVA] = () => [];
		render(Page);
		await waitFor(() => expect(old).toBeTypeOf('function'));
		answers[HEALTH] = () => health([measured('new-host')]);
		admin('user-b');
		await waitFor(() => expect(names()).toEqual(['new-host']));
		old(health([measured('old-private-host')]));
		await new Promise((resolve) => setTimeout(resolve, 0));
		expect(names()).toEqual(['new-host']);
		admin('user-b', false);
		await waitFor(() => expect(names()).toEqual([]));
		expect(source('observation')).toBe('unavailable');
	});

	it('holds phone cards open with the structure of a real card, outside the accessibility tree and tab order', async () => {
		viewport.desktop = false;
		localStorage.setItem('admin-hypervisors.hostCount', '3');
		answers[NOVA] = () => [nova('hv-1', 'compute-1.example', 'compute-1')];
		answers[HEALTH] = never;
		render(Page);
		await waitFor(() => expect(screen.getAllByText('48 / 64').length).toBeGreaterThan(0));
		const held = [...document.querySelectorAll('[data-host-placeholder]')];
		expect(held).toHaveLength(2);
		const parts = (card: Element) => ['article', '.host-name', '.signals li', '.host-card-value', 'summary'].map((selector) => card.querySelectorAll(selector).length);
		const real = [...document.querySelectorAll('article')].find((card) => !card.closest('[data-host-placeholder]'))!.parentElement!;
		for (const card of held) {
			expect(card.getAttribute('aria-hidden')).toBe('true');
			expect(card.hasAttribute('inert')).toBe(true);
			expect(parts(card)).toEqual([1, 1, 4, 8, 1]);
			expect(card.textContent).not.toMatch(/\d/);
		}
		expect(real.querySelectorAll('article:not([data-host-placeholder] article) .host-card-value')).toHaveLength(8);
	});

	it('gives the phone cards the same values', async () => {
		viewport.desktop = false;
		render(Page);
		await waitFor(() => expect(screen.getAllByText('25%').length).toBeGreaterThan(0));
		expect(screen.queryByRole('table')).toBeNull();
		expect(screen.getAllByText('48 / 64').length).toBeGreaterThan(0);
		expect(screen.getAllByText('store-1').length).toBeGreaterThan(0);
	});
});

describe('measured trends', () => {
	it('does not connect points across missing samples or missed collection rounds', () => {
		expect(continuousMetricTail([{ ts: 100, value: 80 }, { ts: 110, value: null }, { ts: 120, value: 20 }, { ts: 130, value: 30 }])).toEqual([20, 30]);
		expect(continuousMetricTail([{ ts: 100, value: 80 }, { ts: 150, value: 20 }, { ts: 160, value: 30 }])).toEqual([20, 30]);
		expect(continuousMetricTail([{ ts: 100, value: 80 }, { ts: 110, value: null }])).toEqual([]);
	});

	it('distinguishes measured zero from missing utilization', async () => {
		const { rerender } = render(HostMetricCell, { metric: { value: 0, unit: '%', series: [] }, verified: true, label: 'CPU' });
		expect(screen.getByLabelText('CPU: 0%')).toBeTruthy();
		await rerender({ metric: { value: null, unit: '%', series: [] }, verified: true, label: 'CPU' });
		expect(screen.queryByText('0%')).toBeNull();
		expect(screen.getByLabelText(`CPU: ${t('hostHealth.unmeasured')}`)).toBeTruthy();
	});
});
