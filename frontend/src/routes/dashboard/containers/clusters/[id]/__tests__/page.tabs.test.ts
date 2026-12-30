import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import { auth } from '$lib/stores/auth';
import type { Cluster, StackResource } from '$lib/types/cluster';
import { t as tc } from '$lib/i18n/ns/common';

const { mockGet, polling } = vi.hoisted(() => ({ mockGet: vi.fn(), polling: vi.fn<(force?: boolean) => void>() }));

vi.mock('$app/state', async () => (await import('../../../../../../__mocks__/sveltekit/store-page.svelte')).storePage(() => ({
	page: writable({ params: { id: 'cluster-1' }, data: {} }),
})));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'token', projectId: 'project' }),
	authReady: writable(true),
	projectSwitching: writable(false),
}));
vi.mock('$lib/api/client', () => ({
	api: { get: mockGet, delete: vi.fn() },
	ApiError: class ApiError extends Error { status = 500; },
}));
vi.mock('$lib/utils/autoRefresh.svelte', () => ({
	createAutoRefresh: (callback: (force?: boolean) => void) => {
		polling.mockImplementation(callback);
		return { active: false, intervalSeconds: 10, intervalOptions: [10, 15, 30, 60] };
	},
}));

import Page from '../+page.svelte';

const cluster: Cluster = {
	id: 'cluster-1',
	name: 'cluster',
	status: 'CREATE_COMPLETE',
	status_reason: null,
	cluster_template_id: 'template-1',
	master_count: 1,
	node_count: 2,
	api_address: null,
	coe_version: null,
	keypair: null,
	create_timeout: null,
	created_at: '2026-01-01T00:00:00Z',
	updated_at: null,
	stack_id: 'stack-1',
};

describe('K3s cluster detail tabs', () => {
	beforeEach(() => {
		mockGet.mockReset();
		auth.set({ token: 'token', projectId: 'project' } as Parameters<typeof auth.set>[0]);
	});

	it('polls detail while resources are pending, then keeps settled resources on failure', async () => {
		const pending = Promise.withResolvers<StackResource[]>();
		const row: StackResource = {
			resource_name: 'working-node', resource_status: 'CREATE_COMPLETE', resource_type: 'OS::Nova::Server',
			physical_resource_id: 'server-1', resource_status_reason: null, created_at: '2026-01-01T00:00:00Z',
		};
		let detailReads = 0;
		let resourceReads = 0;
		mockGet.mockImplementation((path: string) => {
			if (path.endsWith('/stack/resources')) {
				return ++resourceReads === 1 ? pending.promise : Promise.reject(new Error('unavailable'));
			}
			return Promise.resolve({ ...cluster, name: `cluster-${++detailReads}` });
		});
		const rendered = render(Page);
		await fireEvent.click(await screen.findByRole('tab', { name: '스택 리소스' }));
		const headers = [...rendered.container.querySelectorAll('thead th')];
		expect(headers).toHaveLength(5);
		expect(rendered.container.querySelector('tbody td')?.getAttribute('colspan')).toBe('5');
		polling();
		await screen.findByRole('heading', { name: 'cluster-2' });
		polling();
		await screen.findByRole('heading', { name: 'cluster-3' });
		expect(resourceReads).toBe(1);
		pending.resolve([row]);
		await screen.findByText('working-node');
		const cells = [...rendered.container.querySelectorAll('tbody tr:first-child td')].map(node => node.textContent?.trim());
		expect(cells.slice(0, 4)).toEqual(['working-node', 'OS::Nova::Server', 'server-1', 'CREATE_COMPLETE']);
		expect(cells).toHaveLength(headers.length);
		polling();
		await screen.findByText(new RegExp(tc('table.lastSuccessfulRead')));
		expect(screen.getByText('working-node')).toBeTruthy();
	});

	it('discards a pending response and resets tabs when the project changes', async () => {
		const old = Promise.withResolvers<Cluster>();
		mockGet.mockImplementation((_path: string, _token: string, project: string) => (
			project === 'project' ? old.promise : Promise.resolve({ ...cluster, name: 'new-project-cluster' })
		));
		render(Page);
		await waitFor(() => expect(mockGet).toHaveBeenCalledTimes(1));
		auth.update(value => ({ ...value, projectId: 'next-project' }));
		await screen.findByRole('heading', { name: 'new-project-cluster' });
		old.resolve({ ...cluster, name: 'old-project-cluster' });
		await old.promise;
		expect(screen.queryByText('old-project-cluster')).toBeNull();
	});

	it('defers hidden tabs and remembers a successfully loaded empty tab', async () => {
		const resources = Promise.withResolvers<[]>();
		mockGet.mockImplementation((path: string) => {
			if (path === '/api/v1/clusters/cluster-1') return Promise.resolve(cluster);
			if (path.endsWith('/stack/resources')) return resources.promise;
			throw new Error(`unexpected GET ${path}`);
		});

		render(Page);
		const resourcesTab = await screen.findByRole('tab', { name: '스택 리소스' });
		expect(mockGet).toHaveBeenCalledOnce();

		await fireEvent.focus(resourcesTab);
		await fireEvent.click(resourcesTab);
		expect(mockGet).toHaveBeenCalledTimes(2);
		resources.resolve([]);
		await vi.waitFor(() => expect(screen.getByText('스택 리소스 정보를 불러올 수 없습니다')).toBeTruthy());

		await fireEvent.blur(resourcesTab);
		await fireEvent.focus(resourcesTab);
		expect(mockGet).toHaveBeenCalledTimes(2);
	});

  it('retains resource regex, filters and sort across refresh, tab unmounts and unavailable values', async () => {
    const resource = (name: string, status = 'CREATE_COMPLETE'): StackResource => ({
      resource_name: name, resource_status: status, resource_type: 'OS::Nova::Server',
      physical_resource_id: `physical-${name}`, resource_status_reason: null, created_at: '2026-01-01T00:00:00Z',
    });
    let rows = [resource('alpha'), resource('zeta'), resource('failed', 'CREATE_FAILED')];
    mockGet.mockImplementation((path: string) => {
      if (path === '/api/v1/clusters/cluster-1') return Promise.resolve(cluster);
      if (path.endsWith('/stack/resources')) return Promise.resolve(rows);
      throw new Error(`unexpected GET ${path}`);
    });
    const rendered = render(Page);
    await fireEvent.click(await screen.findByRole('tab', { name: '스택 리소스' }));
    await screen.findByText('alpha');
    const search = rendered.container.querySelector('#legacy-cluster-resources-search') as HTMLInputElement;
    await fireEvent.input(search, { target: { value: '^(alpha|zeta|failed)$' } });
    let headings = within(rendered.container.querySelector('thead')!);
    await fireEvent.click(headings.getByRole('button', { name: tc('table.filterColumn', { column: '상태' }) }));
    const menu = screen.getByRole('dialog', { name: tc('table.filterColumn', { column: '상태' }) });
    await fireEvent.click(within(menu).getByLabelText('CREATE_COMPLETE'));
    await fireEvent.keyDown(menu, { key: 'Escape' });
    for (const direction of ['none', 'ascending'] as const) {
      await fireEvent.click(headings.getByRole('button', { name: tc('table.sortColumn', { column: '리소스 이름', direction: tc(`table.${direction}`) }) }));
    }
    rows = [resource('alpha'), resource('zeta'), resource('beta')];
    await fireEvent.click(screen.getByRole('button', { name: '새로고침' }));
    await vi.waitFor(() => expect([...rendered.container.querySelectorAll('tbody tr')].map(row => row.firstElementChild?.textContent)).toEqual(['zeta', 'alpha']));
    expect(search.value).toBe('^(alpha|zeta|failed)$');

    await fireEvent.click(screen.getByRole('tab', { name: '상세' }));
    await fireEvent.click(screen.getByRole('tab', { name: '스택 리소스' }));
    expect((rendered.container.querySelector('#legacy-cluster-resources-search') as HTMLInputElement).value).toBe('^(alpha|zeta|failed)$');
    expect(rendered.container.querySelector('th[aria-sort="descending"]')).toBeTruthy();
    headings = within(rendered.container.querySelector('thead')!);
    rows = [resource('alpha', 'CREATE_FAILED')];
    await fireEvent.click(screen.getByRole('button', { name: '새로고침' }));
    await vi.waitFor(() => expect(rendered.container.querySelector('tbody > tr:first-child > td')?.getAttribute('colspan')).toBe('5'));
    expect(headings.getByRole('button', { name: tc('table.filterColumn', { column: '상태' }) })).toBeTruthy();
    await fireEvent.click(headings.getByRole('button', { name: tc('table.filterColumn', { column: '상태' }) }));
    expect(screen.getByLabelText('CREATE_COMPLETE')).toBeTruthy();
    await fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
    await fireEvent.input(rendered.container.querySelector('#legacy-cluster-resources-search')!, { target: { value: '[' } });
    expect(screen.getByText(tc('table.regexError'))).toBeTruthy();
    expect(rendered.container.querySelector('tbody > tr:first-child > td')?.getAttribute('colspan')).toBe('5');
  });
});
