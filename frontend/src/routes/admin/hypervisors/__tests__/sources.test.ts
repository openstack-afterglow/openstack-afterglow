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
import { auth } from '$lib/stores/auth';
import { t } from '$lib/i18n/ns/admin-compute';
import HostMetricCell from '$lib/components/admin/hypervisors/HostMetricCell.svelte';
import { continuousMetricTail } from '$lib/types/hostHealth';
import Page from '../+page.svelte';

const NOVA = '/api/v1/admin/hypervisors';
const GPU = '/api/v1/admin/gpu-hosts';
const HEALTH = '/api/v1/admin/host-health';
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
	Object.assign(answers, { [NOVA]: () => [nova('hv-1', 'compute-1.example', 'compute-1')], [GPU]: () => gpus(), [HEALTH]: () => health() });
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
		await waitFor(() => expect(get.mock.calls.map(([path]) => path).toSorted()).toEqual([GPU, HEALTH, '/api/v1/admin/host-providers', NOVA]));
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
			expect(parts(card)).toEqual([1, 1, 4, 6, 1]);
			expect(card.textContent).not.toMatch(/\d/);
		}
		expect(real.querySelectorAll('article:not([data-host-placeholder] article) .host-card-value')).toHaveLength(6);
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
