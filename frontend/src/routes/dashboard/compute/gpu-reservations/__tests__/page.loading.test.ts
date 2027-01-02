import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { derived, writable } from 'svelte/store';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('$lib/api/client', () => ({
	api: { get: mocks.get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn(), withExperience() { return this; } },
	ApiError: class extends Error { status = 500; },
	getBaseUrl: () => 'http://localhost:8000',
}));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), pushState: vi.fn(), replaceState: vi.fn() }));
vi.mock('$lib/api/mutations', () => ({ apiMut: (_label: string, dispatch: () => Promise<unknown>) => dispatch() }));
vi.mock('$lib/stores/auth', () => {
	const auth = writable({ token: 'token-a', projectId: 'project-a', userId: 'user-a', username: 'pieroot', canWrite: true });
	return { auth, authReady: writable(true), projectSwitching: writable(false), logoutInProgress: writable(false), isMockAuthActive: () => false, canWrite: derived(auth, ($auth) => $auth.canWrite) };
});

import { t } from '$lib/i18n/ns/instance';
import { t as tr } from '$lib/i18n/ns/gpu-reservation';
import { t as tm } from '$lib/i18n/ns/gpu-resident';
import Page from '../+page.svelte';

function deferredSettings() {
	const settings = Promise.withResolvers<Record<string, unknown>>();
	mocks.get.mockImplementation((path: string) => {
		if (path === '/api/v1/gpu-reservations/booking-quota') return Promise.resolve({ used: 0, limit: 4, next_release_at: null, next_available_at: null });
		if (path === '/api/v1/gpu-reservations/settings/booking-quota') return Promise.resolve({ default_limit: null, system_default: 4, users: [] });
		if (path === '/api/v1/gpu-reservations/settings') return settings.promise;
		if (path === '/api/v1/gpu-reservations/capacity') return Promise.resolve({ profiles: [] });
		if (path.startsWith('/api/v1/gpu-reservations/resident-metrics')) return Promise.resolve({ lanes: [] });
		if (path.startsWith('/api/v1/gpu-reservations')) return Promise.resolve({ items: [], next_cursor: null });
		return Promise.resolve([]);
	});
	return settings;
}

const settings = (mode: 'on_demand' | 'resident') => ({
	mode,
	can_manage: false,
	resident_instances: [],
	management_account: null,
	management_public_key: null,
});

describe('GPU reservation page initial load', () => {
	afterEach(() => {
		cleanup();
		mocks.get.mockReset();
	});

	it('does not render the on-demand header or schedule before resident settings arrive', async () => {
		const pending = deferredSettings();
		render(Page);

		expect(await screen.findByRole('status')).toBeTruthy();
		expect(screen.queryByText(t('gpuReservation.intro'))).toBeNull();
		expect(screen.queryByRole('heading', { name: t('gpuReservation.reservations') })).toBeNull();

		pending.resolve(settings('resident'));
		expect(await screen.findByRole('heading', { level: 2, name: tr('timeline.title') })).toBeTruthy();
		expect(screen.queryByText(t('gpuReservation.intro'))).toBeNull();
		expect(screen.queryByRole('heading', { name: t('gpuReservation.reservations') })).toBeNull();
	});

	it('renders the on-demand header and schedule once on-demand settings arrive', async () => {
		const pending = deferredSettings();
		render(Page);
		expect(await screen.findByRole('status')).toBeTruthy();
		expect(screen.queryByText(t('gpuReservation.intro'))).toBeNull();

		pending.resolve(settings('on_demand'));
		expect(await screen.findByText(t('gpuReservation.intro'))).toBeTruthy();
		expect(screen.getByRole('heading', { name: t('gpuReservation.reservations') })).toBeTruthy();
	});

	it('offers early completion once a refresh shows that the booking has started', async () => {
		const at = (minutes: number) => new Date(Date.now() + minutes * 60_000).toISOString();
		const row = {
			reservation_id: 'r1', mode: 'resident', resident_id: 'lane-a', gpu_profile: 'rtx-3090', gpu_count: 1,
			starts_at: at(-1), ends_at: at(59), note: null, booked_by: 'pieroot', status: 'provisioning', revision: 'a'.repeat(32),
			instance_id: null, instance_request: null, last_error_code: null, running_after_end: false, can_manage: true, access: null,
		};
		let current: Record<string, unknown> = row;
		mocks.get.mockImplementation((path: string) => {
			if (path === '/api/v1/gpu-reservations/settings') return Promise.resolve({ ...settings('resident'), resident_instances: [{ resident_id: 'lane-a', name: 'lane-a', gpu_profile: 'rtx-3090', gpu_count: 1, status: 'ready', ready: true }] });
			if (path === '/api/v1/gpu-reservations/capacity') return Promise.resolve({ profiles: [] });
			if (path.startsWith('/api/v1/gpu-reservations/resident-metrics')) return Promise.resolve({ lanes: [], step_s: 60 });
			if (path.startsWith('/api/v1/gpu-reservations/keys')) return Promise.resolve({ keys: [] });
			if (path.startsWith('/api/v1/gpu-reservations')) return Promise.resolve({ items: [current], next_cursor: null });
			return Promise.resolve([]);
		});
		render(Page);
		await fireEvent.click(await screen.findByRole('button', { name: tr('timeline.listView') }));
		const finish = new RegExp(tr('reserve.finishNow'));
		expect(await screen.findByRole('button', { name: new RegExp(tr('reserve.view')) })).toBeTruthy();
		expect(screen.queryByRole('button', { name: finish })).toBeNull();

		current = { ...row, status: 'active', instance_id: 'srv-a' };
		await fireEvent.click(screen.getByRole('button', { name: '지금 새로고침' }));
		expect(await screen.findByRole('button', { name: finish })).toBeTruthy();
	});

	it('tells in the booking list why the instance is not available, but not for an ended booking', async () => {
		const at = (minutes: number) => new Date(Date.now() + minutes * 60_000).toISOString();
		const row = {
			reservation_id: 'r1', mode: 'resident', resident_id: 'lane-a', gpu_profile: 'rtx-3090', gpu_count: 1,
			starts_at: at(-60), ends_at: at(60), note: null, booked_by: 'pieroot', status: 'active', revision: 'a'.repeat(32),
			instance_id: 'srv-a', instance_request: null, last_error_code: 'gpu_resident_resizing', running_after_end: false, can_manage: true, access: null,
		};
		const items = [
			row,
			{ ...row, reservation_id: 'r2', starts_at: at(61), ends_at: at(90), status: 'waiting_capacity', last_error_code: 'gpu_resident_resize_attention' },
			{ ...row, reservation_id: 'r3', starts_at: at(-120), ends_at: at(-60), status: 'completed' },
		];
		mocks.get.mockImplementation((path: string) => {
			if (path === '/api/v1/gpu-reservations/settings') return Promise.resolve({ ...settings('resident'), resident_instances: [{ resident_id: 'lane-a', name: 'lane-a', gpu_profile: 'rtx-3090', gpu_count: 1, status: 'resizing', ready: false }] });
			if (path === '/api/v1/gpu-reservations/capacity') return Promise.resolve({ profiles: [] });
			if (path.startsWith('/api/v1/gpu-reservations/resident-metrics')) return Promise.resolve({ lanes: [], step_s: 60 });
			if (path.startsWith('/api/v1/gpu-reservations/keys')) return Promise.resolve({ keys: [] });
			if (path.startsWith('/api/v1/gpu-reservations')) return Promise.resolve({ items, next_cursor: null });
			return Promise.resolve([]);
		});
		render(Page);
		await fireEvent.click(await screen.findByRole('button', { name: tr('timeline.listView') }));
		expect(await screen.findAllByText(tm('resize.bookingWorking'))).toHaveLength(1);
		expect(screen.getAllByText(tm('resize.bookingAttention'))).toHaveLength(1);
	});
});
