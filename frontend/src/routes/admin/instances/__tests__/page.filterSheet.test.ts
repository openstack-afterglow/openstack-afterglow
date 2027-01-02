import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import { t as commonT } from '$lib/i18n/ns/common';
import { t } from '$lib/i18n/ns/admin-compute';
import { ApiError } from '$lib/api/errors';

const { mockGet, mockPrefetch, viewport } = vi.hoisted(() => {
	// Mobile card mode: only the shared 767.98px query matches.
	const viewport = { desktop: false, events: new EventTarget() };
	vi.stubGlobal('matchMedia', (media: string) => ({
		media,
		get matches() { return viewport.desktop ? media.includes('min-width: 1024px') : media.includes('max-width: 767.98px'); },
		onchange: null,
		addEventListener: viewport.events.addEventListener.bind(viewport.events),
		removeEventListener: viewport.events.removeEventListener.bind(viewport.events),
		dispatchEvent: () => false,
		addListener: () => undefined,
		removeListener: () => undefined,
	}));
	return { mockGet: vi.fn(), mockPrefetch: vi.fn(), viewport };
});

vi.mock('$lib/api/client', () => ({ api: { get: mockGet, prefetch: mockPrefetch, post: vi.fn() } }));
vi.mock('$lib/stores/auth', () => ({ auth: writable({ token: 'token', projectId: 'project' }) }));
vi.mock('$lib/utils/autoRefresh.svelte', () => ({
	createAutoRefresh: () => ({ active: false, intervalSeconds: 15, intervalOptions: [10, 15, 30, 60], setBoost: vi.fn() }),
}));

import Page from '../+page.svelte';

const listRequests = () => mockGet.mock.calls.map(([path]) => String(path)).filter((path) => path.startsWith('/api/v1/admin/all-instances'));

const query = (path: string) => new URL(path, 'https://example.test').searchParams;
const row = { id: 'vm', name: 'Listed instance', status: 'ACTIVE', project_id: 'project', fixed_ips: ['10.0.0.1', '2001:db8::1'], floating_ips: ['203.0.113.5', '2001:db8:2::5'] };
const expand = (sheet: HTMLElement, column: string) => fireEvent.click(within(sheet).getByRole('button', { name: commonT('table.filterColumn', { column }) }));
const apply = () => fireEvent.click(screen.getByRole('button', { name: commonT('table.apply') }));

describe('admin instances mobile filter sheet', () => {
	beforeEach(() => {
		mockGet.mockReset().mockImplementation((path: string) => {
			if (path.startsWith('/api/v1/admin/all-instances')) return Promise.resolve({ items: [row], next_marker: null });
			if (path.endsWith('/health')) return Promise.resolve(null);
			return Promise.resolve([]);
		});
		mockPrefetch.mockReset().mockResolvedValue(undefined);
	});

	afterEach(() => { viewport.desktop = false; viewport.events.dispatchEvent(new Event('change')); vi.clearAllMocks(); });

	it('aligns desktop header and cell order for Created, Fixed IP, and Floating IP', async () => {
		viewport.desktop = true;
		viewport.events.dispatchEvent(new Event('change'));
		mockGet.mockImplementation((path: string) => Promise.resolve(path.startsWith('/api/v1/admin/all-instances')
			? { items: [{ ...row, created_at: '2026-12-01T04:00:00Z' }], next_cursor: null }
			: []));
		const { container } = render(Page);
		const table = await screen.findByRole('table', { name: t('instances.page.title') });
		await within(table).findByText(row.name);
		const headers = Array.from(container.querySelectorAll('thead tr th'));
		const cells = Array.from(container.querySelectorAll('tbody tr:first-child td'));
		expect(headers).toHaveLength(9);
		expect(cells).toHaveLength(headers.length);
		const labels = headers.map(header => header.textContent?.trim());
		expect(labels.slice(-3)).toEqual((['createdAt', 'fixedIp', 'floatingIp'] as const).map(key => t(`instances.table.${key}`)));
		expect(labels.filter(label => label === t('instances.table.fixedIp'))).toHaveLength(1);
		expect(labels.filter(label => label === t('instances.table.floatingIp'))).toHaveLength(1);
		expect(cells.at(-3)?.textContent).toContain('2026-12-01');
		expect(cells.at(-2)?.textContent).toContain(row.fixed_ips[1]);
		expect(cells.at(-1)?.textContent).toContain(row.floating_ips[1]);
	});

	it('applies two provider filters and a sort with exactly one list query', async () => {
		render(Page);
		expect(await screen.findByText('Listed instance')).toBeTruthy();
		const before = listRequests().length;

		await fireEvent.click(screen.getByRole('button', { name: new RegExp(`^${commonT('table.filters')}`) }));
		const sheet = screen.getByRole('dialog', { name: commonT('table.filtersTitle') });
		await fireEvent.change(within(sheet).getByRole('combobox', { name: commonT('table.sortBy') }), { target: { value: 'name' } });
		await fireEvent.click(within(sheet).getByRole('button', { name: commonT('table.descending') }));
		await expand(sheet, t('instances.table.status'));
		await fireEvent.click(within(sheet).getByRole('checkbox', { name: 'SHUTOFF' }));
		await expand(sheet, t('instances.table.name'));
		await fireEvent.input(within(sheet).getByRole('textbox', { name: commonT('table.filterValue') }), { target: { value: 'web' } });
		await fireEvent.click(within(sheet).getByRole('button', { name: commonT('table.apply') }));
		expect(listRequests()).toHaveLength(before);

		await fireEvent.click(within(sheet).getByRole('button', { name: commonT('table.applyQuery') }));
		expect(listRequests()).toHaveLength(before + 1);
		const query = new URL(listRequests().at(-1)!, 'https://example.test').searchParams;
		expect(query.get('name')).toBe('web');
		expect(query.get('status')).toBe('SHUTOFF');
		expect(query.get('sort')).toBe('name_desc');
	});

	it('shows separate addresses in the mobile card and includes both groups in regex search', async () => {
		render(Page);
		await screen.findByText('Listed instance');
		expect(screen.queryByRole('table', { name: t('instances.page.title') })).toBeNull();
		const fixed = within(screen.getByText(`${t('instances.table.fixedIp')}:`));
		const floating = within(screen.getByText(`${t('instances.table.floatingIp')}:`));
		for (const address of row.fixed_ips) expect(fixed.getByText(address)).toBeTruthy();
		for (const address of row.floating_ips) expect(floating.getByText(address)).toBeTruthy();
		const before = listRequests().length;
		await fireEvent.click(screen.getByRole('button', { name: new RegExp(`^${commonT('table.filters')}`) }));
		const sheet = screen.getByRole('dialog', { name: commonT('table.filtersTitle') });
		for (const [column, address] of [[t('instances.table.fixedIp'), row.fixed_ips[1]], [t('instances.table.floatingIp'), row.floating_ips[1]]]) {
			await expand(sheet, column);
			await fireEvent.input(within(sheet).getByRole('searchbox'), { target: { value: address } });
			await fireEvent.click(within(sheet).getByRole('checkbox', { name: address }));
			expect(screen.getByText(row.name)).toBeTruthy();
		}
		await fireEvent.click(within(sheet).getByRole('button', { name: commonT('table.applyQuery') }));
		expect(listRequests()).toHaveLength(before);
	});

	it('offers known CIDRs, applies both IP filters together and resets to the first page', async () => {
		mockGet.mockImplementation((path: string) => {
			if (path === '/api/v1/admin/all-subnets') return Promise.resolve([{ cidr: '10.0.0.0/24' }, { cidr: '10.0.0.0/24' }]);
			if (!path.startsWith('/api/v1/admin/all-instances')) return Promise.resolve([]);
			const name = query(path).has('marker') ? 'Page two' : query(path).has('ip') ? 'Filtered page one' : row.name;
			return Promise.resolve({ items: [{ ...row, name }], next_marker: 'next' });
		});
		const { container } = render(Page);
		await screen.findByText(row.name);
		await waitFor(() => expect(container.querySelectorAll('datalist option')).toHaveLength(1));
		expect(container.querySelector('datalist option')?.getAttribute('value')).toBe('10.0.0.0/24');
		await fireEvent.click(screen.getByRole('button', { name: commonT('pagination.next') }));
		await screen.findByText('Page two');
		expect(query(listRequests().at(-1)!).get('marker')).toBe('next');
		const before = listRequests().length;
		await fireEvent.input(screen.getByLabelText(t('instances.filters.exactIp')), { target: { value: '2001:db8::1' } });
		await fireEvent.input(screen.getByLabelText(t('instances.filters.ipRange')), { target: { value: '2001:db8::/64' } });
		await apply();
		await screen.findByText('Filtered page one');
		expect(listRequests()).toHaveLength(before + 1);
		const params = query(listRequests().at(-1)!);
		expect(params.get('ip')).toBe('2001:db8::1');
		expect(params.get('ip_cidr')).toBe('2001:db8::/64');
		expect(params.has('marker')).toBe(false);
		expect(screen.getByText(commonT('pagination.page', { page: 1 }))).toBeTruthy();
		await fireEvent.click(screen.getByRole('button', { name: commonT('pagination.next') }));
		await screen.findByText('Page two');
		const next = query(listRequests().at(-1)!);
		expect(next.get('ip')).toBe('2001:db8::1');
		expect(next.get('ip_cidr')).toBe('2001:db8::/64');
		expect(next.get('marker')).toBe('next');
	});

	it.each([
		['ip', 'instances.filters.exactIp', 'instances.filters.invalidIp', '10.0.0'],
		['ip_cidr', 'instances.filters.ipRange', 'instances.filters.invalidCidr', '2001:db8::/129'],
	] as const)('shows an inline API validation error for %s instead of no results', async (param, label, error, invalid) => {
		mockGet.mockImplementation((path: string) => {
			if (!path.startsWith('/api/v1/admin/all-instances')) return Promise.resolve([]);
			if (query(path).get(param) === invalid) return Promise.reject(new ApiError(422, `inventory_invalid_${param}`));
			return Promise.resolve({ items: [row], next_marker: null });
		});
		render(Page);
		await screen.findByText(row.name);
		const input = screen.getByLabelText(t(label));
		await fireEvent.input(input, { target: { value: invalid } });
		await apply();
		const message = await screen.findByText(t(error));
		expect(message.getAttribute('role')).toBe('alert');
		expect(input.getAttribute('aria-invalid')).toBe('true');
		expect(input.getAttribute('aria-describedby')).toBe(message.id);
		expect(screen.queryByText(t('instances.page.filteredEmpty'))).toBeNull();
		await fireEvent.input(input, { target: { value: '' } });
		await apply();
		await screen.findByText(row.name);
		expect(screen.queryByText(t(error))).toBeNull();
	});

});
