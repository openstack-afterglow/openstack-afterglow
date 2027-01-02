import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_API_BASE: 'http://localhost:8000' } }));
vi.mock('$lib/api/client', () => ({
	api: { get: mocks.get, post: vi.fn(), put: mocks.put, patch: vi.fn(), delete: vi.fn(), withExperience() { return this; } },
	ApiError: class extends Error { status = 500; },
	getBaseUrl: () => 'http://localhost:8000',
}));
vi.mock('$app/state', () => import('../../../../../__mocks__/sveltekit/shallow-history.svelte'));
vi.mock('$app/navigation', () => import('../../../../../__mocks__/sveltekit/shallow-history.svelte'));

import { loadDocument } from '../../../../../__mocks__/sveltekit/shallow-history.svelte';
import { t } from '$lib/i18n/ns/gpu-operations';
import { t as tr } from '$lib/i18n/ns/gpu-reservation';
import { t as tc } from '$lib/i18n/ns/common';
import { t as tv } from '$lib/i18n/ns/gpu-vpn';
import { auth, authReady } from '$lib/stores/auth';
import Page from '../+page.svelte';

const base = '/dashboard/compute/gpu-reservations';
const initialAuth = get(auth);
const settings = (canManage: boolean) => ({ mode: 'resident', can_manage: canManage, resident_instances: [], management_account: null, management_public_key: null });
const vpnRow = (values: object) => ({
	resident_id: 'one', name: 'Lab one', ready: true, enabled: true, required: true, manager_enabled: false, ports: [], gateway_id: 'gw', network_known: true,
	access: 'scheduled', address: '10.0.0.2', ssh_command: null, ...values,
});
const gateway = { gateway_id: 'gw', state: 'ready', last_error_code: null, unused: false, profile: null };
const quotaPath = '/api/v1/gpu-reservations/settings/booking-quota';
let quotaUsers: { user_id: string; name: string; used: number; override: number | null; limit: number }[];
let role: Promise<unknown>;
let vpn: object | null;

beforeEach(() => {
	loadDocument(base);
	auth.set({ ...initialAuth, token: 'test', userId: 'user', sessionId: 'login', projectId: 'alpha', projectName: 'alpha', availableProjects: [{ id: 'alpha', name: 'alpha' }] });
	authReady.set(true);
	quotaUsers = [];
	role = Promise.resolve(settings(false));
	vpn = { available: true, private_only_available: true, can_manage: false, residents: [], gateways: [] };
	mocks.get.mockReset().mockImplementation(async (path: string) => {
		if (path === '/api/v1/gpu-reservations/booking-quota') return { used: 0, limit: 4, next_release_at: null, next_available_at: null };
		if (path === quotaPath) return { default_limit: null, system_default: 4, users: quotaUsers };
		if (path === '/api/v1/gpu-reservations/settings') return role;
		if (path === '/api/v1/gpu-reservations/vpn') { if (!vpn) throw new Error('off'); return vpn; }
		if (path === '/api/v1/gpu-reservations/capacity') return { profiles: [] };
		if (path.endsWith('/resident-instances/status')) return { observed_at: new Date().toISOString(), residents: [] };
		if (path.includes('/resident-metrics')) return { lanes: [], step_s: 60 };
		if (path.includes('/keys')) return { keys: [] };
		if (path.startsWith('/api/v1/gpu-reservations?')) return { items: [], next_cursor: null };
		return [];
	});
});
afterEach(() => { cleanup(); authReady.set(false); auth.set(initialAuth); });

const tabs = () => screen.queryAllByRole('tab').map((tab) => tab.textContent!.trim());
const selected = () => screen.queryAllByRole('tab').find((tab) => tab.getAttribute('aria-selected') === 'true')?.textContent?.trim();
const schedule = () => screen.findByRole('heading', { name: tr('timeline.title') });
const manage = () => screen.queryByRole('heading', { name: tr('resident.title') });
const address = () => window.location.pathname + window.location.search;

describe('tabs of the GPU reservation page', () => {
	it('shows an ordinary user the schedule alone while the VPN does not matter to them', async () => {
		render(Page);
		await schedule();
		await waitFor(() => expect(mocks.get).toHaveBeenCalledWith('/api/v1/gpu-reservations/vpn', 'test', 'alpha', expect.any(Object)));
		expect(tabs()).toEqual([]);
	});

	it('never shows the manager tab before the role is known, then opens the linked tab', async () => {
		const answer = Promise.withResolvers<unknown>();
		role = answer.promise;
		loadDocument(`${base}?tab=manage`);
		render(Page);
		await new Promise((resolve) => setTimeout(resolve, 20));
		expect(tabs()).toEqual([]);
		expect(manage()).toBeNull();
		expect(address()).toBe(`${base}?tab=manage`);
		answer.resolve(settings(true));
		await waitFor(() => expect(selected()).toBe(t('tab.manage')));
		expect(manage()).toBeTruthy();
		expect(screen.queryByRole('heading', { name: tr('mode.title') })).toBeNull();
		expect(address()).toBe(`${base}?tab=manage`);
	});

	it('lets only a legacy per-booking domain move to the instance schedule', async () => {
		role = Promise.resolve({ ...settings(true), mode: 'on_demand' });
		mocks.put.mockReset().mockImplementation(async () => { role = Promise.resolve(settings(true)); });
		loadDocument(`${base}?tab=manage`);
		render(Page);
		await screen.findByRole('heading', { name: tr('mode.title') });
		await fireEvent.click(screen.getByRole('radio', { name: new RegExp(`^${tr('mode.resident.name')}`) }));
		await fireEvent.click(screen.getByRole('button', { name: tr('mode.apply') }));
		expect(mocks.put).toHaveBeenCalledWith('/api/v1/gpu-reservations/settings', { mode: 'resident' }, 'test', 'alpha');
		await waitFor(() => expect(screen.queryByRole('heading', { name: tr('mode.title') })).toBeNull());
	});

	it.each(['manage', 'quota', 'vpn', 'nonsense'])('leads someone who may not see ?tab=%s to the default tab', async (tab) => {
		loadDocument(`${base}?tab=${tab}`);
		render(Page);
		await schedule();
		await waitFor(() => expect(address()).toBe(base));
		expect(manage()).toBeNull();
		expect(mocks.get.mock.calls.some(([path]) => path === quotaPath)).toBe(false);
		expect(mocks.get.mock.calls.some(([path]) => path.endsWith('/resident-instances/status'))).toBe(false);
	});

	it('keeps the tab in the URL and works with Back and Forward', async () => {
		role = Promise.resolve(settings(true));
		render(Page);
		await schedule();
		await fireEvent.click(await screen.findByRole('tab', { name: t('tab.manage') }));
		expect(address()).toBe(`${base}?tab=manage`);
		expect(await screen.findByRole('tabpanel', { name: t('tab.manage') })).toBeTruthy();
		history.back();
		await waitFor(() => expect(selected()).toBe(t('tab.reservations')));
		expect(address()).toBe(base);
		history.forward();
		await waitFor(() => expect(selected()).toBe(t('tab.manage')));
	});

	it('opens quota directly, pages users, and searches by trimmed name or ID', async () => {
		role = Promise.resolve(settings(true));
		quotaUsers = Array.from({ length: 26 }, (_, index) => ({ user_id: `uuid-${index}`, name: `Person ${index}`, used: 0, override: null, limit: 4 }));
		loadDocument(`${base}?tab=quota`);
		render(Page);
		const search = await screen.findByRole('searchbox', { name: tr('quota.search') });
		expect(tabs()).toEqual([t('tab.reservations'), t('tab.manage'), tr('quota.title')]);
		expect(screen.getAllByRole('row')).toHaveLength(26);
		await fireEvent.click(screen.getByRole('button', { name: tc('pagination.next') }));
		expect(screen.getByRole('rowheader', { name: /Person 25/ })).toBeTruthy();
		await fireEvent.input(search, { target: { value: ' PERSON 1 ' } });
		expect(screen.getAllByRole('rowheader')).toHaveLength(11);
		await fireEvent.input(search, { target: { value: 'UUID-2' } });
		expect(screen.getAllByRole('rowheader')).toHaveLength(7);
		await fireEvent.input(search, { target: { value: 'missing' } });
		expect(screen.getByText(tc('search.noMatch'))).toBeTruthy();
		await fireEvent.click(screen.getByRole('tab', { name: t('tab.manage') }));
		expect(screen.queryByRole('heading', { name: tr('quota.title') })).toBeNull();
		history.back();
		await screen.findByRole('tabpanel', { name: tr('quota.title') });
	});

	it('points from a booking that needs the VPN to its tab', async () => {
		vpn = { available: true, private_only_available: true, can_manage: false, residents: [vpnRow({})], gateways: [gateway] };
		render(Page);
		await schedule();
		expect(await screen.findByText(t('vpn.needed', { names: 'Lab one' }))).toBeTruthy();
		expect(tabs()).toEqual([t('tab.reservations'), t('tab.vpn')]);
		await fireEvent.click(screen.getByRole('button', { name: t('vpn.open') }));
		await waitFor(() => expect(selected()).toBe(t('tab.vpn')));
		expect(address()).toBe(`${base}?tab=vpn`);
		expect(screen.getByRole('heading', { name: tv('title') })).toBeTruthy();
	});

	it('hides everything about the VPN while it is unavailable', async () => {
		vpn = { available: false, private_only_available: false, can_manage: true, residents: [], gateways: [] };
		role = Promise.resolve(settings(true));
		loadDocument(`${base}?tab=vpn`);
		render(Page);
		await waitFor(() => expect(address()).toBe(base));
		expect(tabs()).toEqual([t('tab.reservations'), t('tab.manage'), tr('quota.title')]);
	});
});
