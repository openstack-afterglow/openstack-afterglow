import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { activeFilters, filterRows } from '$lib/components/ui/__tests__/filterRows';
import { writable } from 'svelte/store';
import Page from './+page.svelte';
import { auth, authReady, projectSwitching } from '$lib/stores/auth';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { t } from '$lib/i18n/ns/traffic-analytics';
import { t as commonT } from '$lib/i18n/ns/common';
import { networkObservations, observations } from '$lib/components/admin/traffic/__tests__/observations';
import type { TrafficSnapshot } from '$lib/types/trafficAnalytics';
import type * as SvelteReactivity from 'svelte/reactivity';

const viewport = vi.hoisted(() => ({ desktop: true }));
vi.mock('svelte/reactivity', async importOriginal => ({
	...await importOriginal<typeof SvelteReactivity>(),
	MediaQuery: class { get current() { return viewport.desktop; } },
}));

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: { get } }));
vi.mock('$lib/stores/auth', () => ({ auth: writable({ token: 'token-a', userId: 'user-a', projectId: 'project-a', isSystemAdmin: true }), authReady: writable(true), projectSwitching: writable(false) }));
const actor = { token: 'token-a', userId: 'user-a', projectId: 'project-a', isSystemAdmin: true };
beforeEach(() => { viewport.desktop = true; get.mockReset(); initLocale('en'); auth.set(actor as never); authReady.set(true); projectSwitching.set(false); });
afterEach(() => { cleanup(); initLocale('ko'); });

describe('traffic API to UI', () => {
	it.each([true, false])('renders API address ranges and evidence with exact metrics in desktop=%s', async (desktop) => {
		viewport.desktop = desktop;
		const networks = networkObservations();
		get.mockResolvedValue(observations({ networks })); render(Page);
		const section = await screen.findByRole('region', { name: t('networks.title') });
		for (const row of networks) {
			const candidates = within(section).getAllByText(row.network).map(label => label.closest(desktop ? 'tr' : 'article')!);
			const container = candidates.find(candidate => within(candidate).queryByText(t(`networks.bases.${row.basis}`)))!;
			expect(container).toBeTruthy();
			if (desktop) expect(within(container).getAllByRole('cell').slice(-2).map(cell => cell.textContent)).toEqual([String(row.requests), String(row.errors)]);
			else for (const [key, value] of [['requests', row.requests], ['errors', row.errors]] as const) {
				expect(within(container).getByText(t(`metrics.${key}`), { selector: 'dt' }).nextElementSibling?.textContent).toBe(String(value));
			}
		}
		expect(screen.getByRole('button', { name: /\(XX\)/ })).toBeTruthy();
		expect(get).toHaveBeenCalledTimes(1);
	});
	it.each(['source', 'range', 'origin'] as const)('keeps network rows inside the %s response fence', async (control) => {
		const pending = Promise.withResolvers<TrafficSnapshot>();
		const current = observations({ networks: [networkObservations()[2]], routes: [] });
		if (control === 'source') current.source = 'frontend';
		else if (control === 'range') current.range = '7d';
		else { current.origin = 'unknown'; current.origins = { internal: 0, external: 0, unknown: 10, legacy_unclassified: 0 }; }
		get.mockImplementationOnce(() => pending.promise).mockResolvedValue(current);
		render(Page); await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
		await fireEvent.change(screen.getByLabelText(t(`controls.${control}`)), { target: { value: control === 'source' ? 'frontend' : control === 'range' ? '7d' : 'unknown' } });
		await screen.findByText('10.8.0.0/16');
		pending.resolve(observations({ networks: [networkObservations()[0]] }));
		await waitFor(() => expect(screen.queryByText('172.30.0.0/16')).toBeNull());
		expect(screen.getByText('10.8.0.0/16')).toBeTruthy();
	});
	it('rejects malformed network data at the API boundary instead of showing partial trusted-looking rows', async () => {
		const row = networkObservations()[0];
		get.mockResolvedValue({ ...observations(), networks: [row, { ...row, network: '172.30.1.99/32' }] }); render(Page);
		await screen.findByText(t('loadFailed'));
		expect(screen.queryByText('172.30.0.0/16')).toBeNull();
		expect(screen.queryByText('172.30.1.99/32')).toBeNull();
	});
	it('keeps compact route diagnostics, measured values and country selection without extra reads', async () => {
		viewport.desktop = false;
		get.mockResolvedValue(observations()); render(Page);
		const route = (await screen.findByText('/admin')).closest('article')!;
		expect(within(route).getByText(t('metrics.requests'), { selector: 'dt' }).nextElementSibling?.textContent).toBe('10');
		expect(within(route).getByText(t('metrics.errors'), { selector: 'dt' }).nextElementSibling?.textContent).toBe('2');
		const disclosure = route.querySelector('summary');
		expect(disclosure).toBeTruthy(); await fireEvent.click(disclosure!);
		expect(within(route).getByText(t('origins.internal'), { selector: 'dt' }).nextElementSibling?.textContent).toBe('3');
		await fireEvent.click(screen.getByRole('button', { name: /\(US\)/ }));
		expect((screen.getByLabelText(t('map.select')) as HTMLSelectElement).value).toBe('US');
		expect(get).toHaveBeenCalledTimes(1);
	});
	it('loads the admin aggregate with source/range and current credentials, and renders real observed categories', async () => {
		get.mockResolvedValue(observations()); render(Page);
		await screen.findByText('/admin');
		expect(get).toHaveBeenCalledExactlyOnceWith('/api/v1/admin/monitoring/traffic?range=24h&source=backend&origin=all', actor.token, actor.projectId, { refresh: true });
		expect(screen.getByRole('link', { name: t('routes.topology') }).getAttribute('href')).toBe('/admin/infrastructure-topology');
		expect(screen.getByText(t('routes.note'))).toBeTruthy(); expect(screen.getByText(t('coverage.partial'), { exact: false })).toBeTruthy();
	});
	it('separates source snapshots and ignores a late previous-source response', async () => {
		const pending = Promise.withResolvers<TrafficSnapshot>();
		get.mockImplementationOnce(() => pending.promise).mockResolvedValue(observations({ source: 'frontend', routes: [{ ...observations().routes[0], route: '/frontend-observed' }] }));
		render(Page); await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
		await fireEvent.change(screen.getByLabelText(t('controls.source')), { target: { value: 'frontend' } });
		await screen.findByText('/frontend-observed'); pending.resolve(observations({ routes: [{ ...observations().routes[0], route: '/old-backend' }] }));
		await waitFor(() => expect(screen.queryByText('/old-backend')).toBeNull());
		expect(screen.getByText(t('coverage.frontend'))).toBeTruthy();
	});
	it('changes range without mixing prior totals and refreshes the selected source', async () => {
		get.mockResolvedValueOnce(observations()).mockResolvedValueOnce(observations({ range: '7d', routes: [{ ...observations().routes[0], route: '/week-observed' }] })).mockResolvedValue(observations({ range: '7d', routes: [{ ...observations().routes[0], route: '/fresh-observed' }] })); render(Page); await screen.findByText('/admin');
		await fireEvent.change(screen.getByLabelText(t('controls.range')), { target: { value: '7d' } });
		await screen.findByText('/week-observed'); expect(screen.queryByText('/admin')).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: t('controls.refresh') }));
		await screen.findByText('/fresh-observed'); expect(screen.queryByText('/week-observed')).toBeNull();
	});
	it('keeps origin filters, totals and route breakdowns together and ignores a late all-origin result', async () => {
		const pending = Promise.withResolvers<TrafficSnapshot>();
		const origins = { internal: 0, external: 10, unknown: 0, legacy_unclassified: 0 };
		get.mockImplementationOnce(() => pending.promise).mockResolvedValue(observations({ origin: 'external', origins,
			routes: [{ ...observations().routes[0], route: '/external-observed', origins }] }));
		render(Page); await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
		await fireEvent.change(screen.getByLabelText(t('controls.origin')), { target: { value: 'external' } });
		await screen.findByText('/external-observed');
		expect(get).toHaveBeenLastCalledWith('/api/v1/admin/monitoring/traffic?range=24h&source=backend&origin=external', actor.token, actor.projectId, { refresh: true });
		const breakdown = within(screen.getByText(t('origins.external'), { selector: 'dt' }).closest('dl')!);
		expect(breakdown.getByText(t('origins.external'), { selector: 'dt' }).nextElementSibling?.textContent).toBe('10');
		expect(breakdown.getByText(t('origins.internal'), { selector: 'dt' }).nextElementSibling?.textContent).toBe('0');
		const row = screen.getByText('/external-observed').closest('tr')!;
		expect(within(row).getAllByRole('cell').slice(1, 6).map(cell => cell.textContent)).toEqual(['10', '0', '10', '0', '0']);
		pending.resolve(observations({ routes: [{ ...observations().routes[0], route: '/old-all-origins' }] }));
		await waitFor(() => expect(screen.queryByText('/old-all-origins')).toBeNull());
		expect(screen.getByText('/external-observed')).toBeTruthy();
	});
	it('rejects a same-shape response for a different origin instead of showing its counts', async () => {
		get.mockResolvedValue(observations()); render(Page); await screen.findByText('/admin');
		await fireEvent.change(screen.getByLabelText(t('controls.origin')), { target: { value: 'external' } });
		await screen.findByText(t('loadFailed')); expect(screen.queryByText('/admin')).toBeNull();
	});
	it('does not present a schema/source mismatch as available observations and offers refresh', async () => {
		get.mockResolvedValueOnce(observations({ source: 'frontend' })).mockResolvedValue(observations()); render(Page);
		await screen.findByText(t('loadFailed')); expect(screen.queryByText('/admin')).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: t('controls.refresh') })); await screen.findByText('/admin');
	});
	it.each(['transport', 'malformed'] as const)('masks a settled snapshot after %s failure until a successful refresh', async (failure) => {
		const pending = Promise.withResolvers<TrafficSnapshot>();
		const retry = Promise.withResolvers<TrafficSnapshot>();
		get.mockResolvedValueOnce(observations()).mockImplementationOnce(() => pending.promise).mockImplementationOnce(() => retry.promise);
		render(Page); await screen.findByText('/admin');
		await fireEvent.change(screen.getByLabelText(t('map.select')), { target: { value: 'US' } });
		const selection = screen.getByLabelText(t('map.select')) as HTMLSelectElement;
		await fireEvent.click(screen.getByRole('button', { name: t('controls.refresh') }));
		await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
		expect(screen.getByRole('table', { name: t('routes.title') })).toBeTruthy();
		expect(selection.closest('[hidden]')).toBeNull();
		const filterName = commonT('table.filterColumn', { column: t('routes.category') });
		const filter = within(screen.getByRole('table', { name: t('routes.title') })).getByRole('button', { name: filterName });
		await fireEvent.click(filter);
		const dialog = await screen.findByRole('dialog', { name: filterName });
		expect(within(dialog).getByRole('checkbox', { name: '/admin' })).toBeTruthy();
		if (failure === 'transport') pending.reject(new Error('network failed'));
		else pending.resolve(observations({ source: 'frontend' }));
		await screen.findByText(t('loadFailed'));
		expect(screen.queryByRole('dialog', { name: filterName })).toBeNull();
		expect(screen.queryByRole('checkbox', { name: '/admin' })).toBeNull();
		expect(filter.getAttribute('aria-expanded')).toBe('false');
		const table = screen.getByRole('table', { name: t('routes.title') }) as HTMLTableElement;
		expect(within(table).getByRole('columnheader', { name: t('routes.category') })).toBeTruthy();
		expect(table.tBodies[0].rows[0].textContent).toContain(t('loadFailed'));
		expect(screen.getByText('/admin').closest('[hidden]')).not.toBeNull();
		expect(screen.queryByText('Observed test server only')).toBeNull();
		for (const key of ['coverage.proxy', 'coverage.privacy', 'coverage.source'] as const) expect(screen.getByText(t(key))).toBeTruthy();
		await fireEvent.click(screen.getByRole('button', { name: t('controls.refresh') }));
		await waitFor(() => expect(get).toHaveBeenCalledTimes(3));
		expect(screen.getByRole('table', { name: t('routes.title') })).toBe(table);
		expect(table.tBodies[0].rows[0].textContent).toContain(t('loading'));
		expect(selection.closest('[hidden]')).not.toBeNull();
		retry.resolve(observations({ routes: [{ ...observations().routes[0], route: '/recovered' }] }));
		await screen.findByText('/recovered');
		expect(screen.queryByText('/admin')).toBeNull();
		expect(screen.getByLabelText(t('map.select'))).toBe(selection);
		expect(selection.value).toBe('US');
		expect(selection.closest('[hidden]')).toBeNull();
	});
	it('keeps typed network sorting, search and map selection across an in-flight successful refresh', async () => {
		const pending = Promise.withResolvers<TrafficSnapshot>();
		const networks = networkObservations();
		get.mockResolvedValueOnce(observations({ networks })).mockImplementationOnce(() => pending.promise);
		render(Page);
		const section = await screen.findByRole('region', { name: t('networks.title') });
		await filterRows('^10\\.8', { root: section });
		const sortName = (direction: 'none' | 'ascending') => commonT('table.sortColumn', { column: t('metrics.requests'), direction: commonT(`table.${direction}`) });
		await fireEvent.click(within(section).getByRole('button', { name: sortName('none') }));
		await fireEvent.change(screen.getByLabelText(t('map.select')), { target: { value: 'US' } });
		const selection = screen.getByLabelText(t('map.select')) as HTMLSelectElement;
		await fireEvent.click(screen.getByRole('button', { name: t('controls.refresh') }));
		await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
		expect(section.isConnected).toBe(true);
		expect(activeFilters(section)).toHaveLength(1);
		expect(within(section).queryByText('172.30.0.0/16')).toBeNull();
		expect(within(section).getByRole('button', { name: sortName('ascending') })).toBeTruthy();
		pending.resolve(observations({ networks: networks.map(row => row.network === '10.8.0.0/16' ? { ...row, requests: 3, success: 3, status_2xx: 3 } : row) }));
		await waitFor(() => expect(screen.getByRole('button', { name: t('controls.refresh') }).hasAttribute('disabled')).toBe(false));
		expect(screen.getByRole('region', { name: t('networks.title') })).toBe(section);
		expect(activeFilters(section)).toHaveLength(1);
		expect(within(section).getByRole('button', { name: sortName('ascending') })).toBeTruthy();
		expect(within(section).queryByText('172.30.0.0/16')).toBeNull();
		const row = within(section).getByText('10.8.0.0/16').closest('tr')!;
		expect(within(row).getAllByRole('cell').slice(-2).map(cell => cell.textContent)).toEqual(['3', '0']);
		expect(screen.getByLabelText(t('map.select'))).toBe(selection);
		expect(selection.value).toBe('US');
		expect(get).toHaveBeenCalledTimes(2);
	});
	it.each(['disabled', 'unavailable', 'partial'] as const)('renders %s without fake zero totals or countries', async (state) => {
		get.mockResolvedValue(observations({ state, totals: null, origins: null, countries: [], routes: [], series: [] })); render(Page);
		await screen.findByText(t(`states.${state}`), { exact: false });
		await screen.findByText(t('empty'));
		expect(screen.queryByText('/admin')).toBeNull();
		const origins = within(screen.getByText(t('origins.internal'), { selector: 'dt' }).closest('dl')!);
		for (const origin of ['internal', 'external', 'unknown', 'legacy_unclassified'] as const) {
			expect(origins.getByText(t(`origins.${origin}`), { selector: 'dt' }).nextElementSibling?.textContent).toBe(t('unknown'));
		}
		expect(screen.getAllByText(t('unknown')).length).toBeGreaterThan(0);
	});
	it('masks old authority immediately and drops delayed results across an A→B→A actor transition', async () => {
		const pending = Promise.withResolvers<TrafficSnapshot>();
		get.mockImplementationOnce(() => pending.promise).mockResolvedValue(observations({ routes: [{ ...observations().routes[0], route: '/new-actor' }] }));
		render(Page); await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
		auth.set({ ...actor, token: 'token-b', userId: 'user-b' } as never); await screen.findByText('/new-actor');
		auth.set(actor as never); await waitFor(() => expect(get).toHaveBeenCalledTimes(3)); await screen.findByText('/new-actor');
		pending.resolve(observations({ routes: [{ ...observations().routes[0], route: '/old-private' }] })); await waitFor(() => expect(screen.queryByText('/old-private')).toBeNull());
	});
	it('fences changes of owner even when the token and project stay the same', async () => {
		const pending = Promise.withResolvers<TrafficSnapshot>();
		get.mockImplementationOnce(() => pending.promise).mockResolvedValue(observations({ routes: [{ ...observations().routes[0], route: '/current-owner' }] }));
		render(Page); await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
		auth.set({ ...actor, userId: 'user-b' } as never); await screen.findByText('/current-owner');
		pending.resolve(observations({ routes: [{ ...observations().routes[0], route: '/previous-owner' }] }));
		await waitFor(() => expect(screen.queryByText('/previous-owner')).toBeNull());
		expect(screen.getByText('/current-owner')).toBeTruthy();
	});
	it.each(['unverified', 'switching'] as const)('hides data during %s authority transitions and discards delayed observations', async (transition) => {
		const pending = Promise.withResolvers<TrafficSnapshot>();
		get.mockResolvedValueOnce(observations()).mockImplementationOnce(() => pending.promise).mockResolvedValue(observations({ routes: [{ ...observations().routes[0], route: '/after-transition' }] }));
		render(Page); await screen.findByText('/admin');
		await fireEvent.click(screen.getByRole('button', { name: t('controls.refresh') }));
		await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
		if (transition === 'unverified') authReady.set(false); else projectSwitching.set(true);
		await waitFor(() => expect(screen.getByRole('button', { name: t('controls.refresh') }).hasAttribute('disabled')).toBe(true));
		expect(screen.queryByText('/admin')).toBeNull(); expect(get).toHaveBeenCalledTimes(2);
		pending.resolve(observations({ routes: [{ ...observations().routes[0], route: '/during-transition' }] }));
		await waitFor(() => expect(screen.queryByText('/during-transition')).toBeNull());
		authReady.set(true); projectSwitching.set(false); await screen.findByText('/after-transition');
		expect(screen.queryByText('/during-transition')).toBeNull();
	});
	it('removes observed data on authority loss and never fetches when authority is absent', async () => {
		get.mockResolvedValue(observations()); render(Page); await screen.findByText('/admin');
		auth.set({ ...actor, isSystemAdmin: false } as never); await screen.findByText(t('adminRequired'));
		expect(screen.queryByText('/admin')).toBeNull(); expect(get).toHaveBeenCalledTimes(1);
	});
});
