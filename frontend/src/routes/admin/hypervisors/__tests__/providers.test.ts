import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import type * as Reactivity from 'svelte/reactivity';
import type { HostProviderSnapshot } from '$lib/types/hostProviders';

vi.mock('svelte/reactivity', async importOriginal => {
	const actual = await importOriginal<typeof Reactivity>();
	return { ...actual, MediaQuery: class { get current() { return true; } } };
});
const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: { get, post: vi.fn(), put } }));
vi.mock('$lib/stores/auth', () => ({ auth: writable({}), authReady: writable(true), projectSwitching: writable(false) }));
vi.mock('$lib/utils/autoRefresh.svelte', () => ({ createAutoRefresh: () => ({ active: true, intervalSeconds: 30, intervalOptions: [15, 30, 60] }) }));
import { auth } from '$lib/stores/auth';
import { t } from '$lib/i18n/ns/host-providers';
import Page from '../+page.svelte';

const PROVIDERS = '/api/v1/admin/host-providers';
const names = ['hv-1', 'hv-2', 'hv-3'];
const listed = (id: string) => ({
	id, name: id, service_host: id, host_ip: null, collected_at: new Date().toISOString(), state: 'up', status: 'enabled',
	vcpus: 16, vcpus_used: 4, vcpus_allowed: 64, memory_size_mb: 65536, memory_used_mb: 32768, memory_allowed_mb: 65536,
	local_disk_gb: 100, local_disk_used_gb: 20, running_vms: 1, cpu_model: 'EPYC',
});
const detail = (id: string) => ({ ...listed(id), hypervisor_hostname: id, hypervisor_type: 'QEMU', hypervisor_version: 1, host_time: '', uptime: '', memory_mb: 65536, memory_mb_used: 32768, local_gb: 100, local_gb_used: 20, cpu_info: null, service_id: 's', service_state: 'up', service_updated_at: null, forced_down: false, disabled_reason: null, servers: [] });
const row = (host_id: string, provider_domain_id: string | null) => ({ host_id, host_name: host_id, provider_domain_id, updated_by_user_id: 'admin', updated_at: '2027-01-01T00:00:00+00:00' });
const snapshot = (over: Partial<HostProviderSnapshot> = {}): HostProviderSnapshot => ({
	hosts: [row('hv-2', 'dom-a')], external_servers: [{ domain_id: 'dom-b', servers: 1, gpus: 1 }], domains_complete: true,
	domains: [{ id: 'dom-a', name: 'Lab A', selectable: true }, { id: 'dom-b', name: 'Lab B', selectable: true }, { id: 'dom-p', name: 'Personal', selectable: false }], ...over,
});
const gpu = (name: string, used: number, total: number) => ({ name, gpus: [], gpu_groups: [{ device_name: 'A10', vendor_name: 'NVIDIA', total, used }], gpu_total: total, gpu_used: used });
let providers: () => unknown;
let unread: string[];

beforeEach(() => {
	localStorage.clear();
	providers = () => snapshot();
	unread = [];
	put.mockReset();
	get.mockReset();
	get.mockImplementation(async (path: string) => {
		if (path === PROVIDERS) return providers();
		if (path === '/api/v1/admin/hypervisors') return names.map(listed);
		if (path === '/api/v1/admin/gpu-hosts') return { collected_at: new Date().toISOString(), unread_hosts: unread, hosts: [], summary: {}, gpu_types: [], aggregated_hosts: [gpu('hv-1', 1, 2), gpu('hv-2', 3, 4)] };
		if (path === '/api/v1/admin/host-health') return { enabled: false, interval_seconds: 10, collected_at: null, stale: false, error: null, hosts: [] };
		if (path.startsWith('/api/v1/admin/hypervisors/')) return detail(path.split('/').at(-1)!);
		throw new Error(`Unexpected GET ${path}`);
	});
	auth.set({ token: 'session', userId: 'user-a', projectId: 'project-a', isSystemAdmin: true } as never);
	Element.prototype.animate = vi.fn().mockReturnValue({ finished: Promise.resolve(), cancel: vi.fn(), play: vi.fn() });
	window.matchMedia = vi.fn().mockImplementation((query: string) => ({ matches: true, media: query, addListener: vi.fn(), removeListener: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn() }));
});
afterEach(cleanup);

const badge = (host: string) => document.querySelector(`tr[data-host="${host}"] [data-provider]`);
const summary = (key: string) => document.querySelector(`[data-provider-summary="${key}"]`)?.textContent?.replace(/\s+/g, ' ').trim();
const ready = () => waitFor(() => expect(badge('hv-2')?.textContent).toBe('Lab A'));
async function openHost(host: string) {
	await ready();
	await fireEvent.click(screen.getByRole('button', { name: host }));
	return within(await screen.findByRole('region', { name: t('hostProviders.title') }));
}

describe('who provided each host', () => {
	it('marks every host and sums hosts and GPUs by provider', async () => {
		render(Page);
		await ready();
		expect(badge('hv-1')?.getAttribute('data-provider')).toBe('platform');
		await waitFor(() => expect(summary('platform')).toContain('1/2'));
		expect(summary('platform')).toContain(t('hostProviders.hosts', { count: 2 }));
		expect(summary('dom-a')).toContain('3/4');
		expect(summary('dom-b')).toContain(t('hostProviders.external', { servers: 1, gpus: 1 }));
	});

	it('does not report a too small GPU sum when one host could not be read', async () => {
		unread = ['hv-1'];
		render(Page);
		await ready();
		await waitFor(() => expect(summary('platform')).toContain(t('hostProviders.gpusUnknown')));
		expect(summary('dom-a')).toContain('3/4');
	});

	it('never calls a host platform-owned when the record could not be read', async () => {
		providers = () => { throw new Error('unavailable'); };
		render(Page);
		await waitFor(() => expect(badge('hv-1')?.textContent).toBe(t('hostProviders.unknown')));
		expect(badge('hv-1')?.getAttribute('data-provider')).toBe('unknown');
		expect(summary('platform')).toBeUndefined();
	});

	it('filters the table by provider', async () => {
		render(Page);
		await ready();
		const heading = document.querySelector('thead th')!;
		const control = [...heading.querySelectorAll('.table-column-control')].find((item) => item.textContent?.includes(t('hostProviders.label')))!;
		await fireEvent.click([...control.querySelectorAll('button')].at(-1)!);
		await fireEvent.click(await screen.findByRole('checkbox', { name: /Lab A/ }));
		await waitFor(() => expect([...document.querySelectorAll('tr[data-host]')].map((item) => item.getAttribute('data-host'))).toEqual(['hv-2']));
	});

	it('stores a chosen organization with its reason and shows it in the table', async () => {
		render(Page);
		const section = await openHost('hv-1');
		expect(section.queryByRole('option', { name: 'Personal' })).toBeNull();
		expect(section.queryByRole('button', { name: t('hostProviders.save') })).toBeNull();
		await fireEvent.change(section.getByLabelText(t('hostProviders.select')), { target: { value: 'dom-b' } });
		await fireEvent.input(section.getByLabelText(t('hostProviders.reason')), { target: { value: 'agreement' } });
		put.mockImplementation(async () => { providers = () => snapshot({ hosts: [row('hv-1', 'dom-b'), row('hv-2', 'dom-a')] }); return row('hv-1', 'dom-b'); });
		await fireEvent.click(section.getByRole('button', { name: t('hostProviders.save') }));
		await waitFor(() => expect(section.getByRole('status').textContent).toBe(t('hostProviders.saved')));
		expect(put).toHaveBeenCalledExactlyOnceWith('/api/v1/admin/hypervisors/hv-1/provider', { provider_domain_id: 'dom-b', reason: 'agreement' }, 'session', 'project-a');
		expect(badge('hv-1')?.textContent).toBe('Lab B');
	});

	it('returns a host to the platform and keeps the choice when saving fails', async () => {
		render(Page);
		const section = await openHost('hv-2');
		const select = section.getByLabelText<HTMLSelectElement>(t('hostProviders.select'));
		await fireEvent.change(select, { target: { value: '' } });
		put.mockRejectedValue(new Error('denied'));
		await fireEvent.click(section.getByRole('button', { name: t('hostProviders.save') }));
		expect((await section.findByRole('alert')).textContent).toContain('denied');
		expect(put.mock.calls[0][1]).toEqual({ provider_domain_id: null, reason: null });
		expect(select.value).toBe('');
		expect(badge('hv-2')?.textContent).toBe('Lab A');
	});
});
