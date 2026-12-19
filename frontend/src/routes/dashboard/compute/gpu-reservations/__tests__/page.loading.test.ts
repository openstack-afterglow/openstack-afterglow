import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/svelte';
import { derived, writable } from 'svelte/store';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('$lib/api/client', () => ({
	api: { get: mocks.get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn(), withExperience() { return this; } },
	ApiError: class extends Error { status = 500; },
}));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$lib/api/mutations', () => ({ apiMut: (_label: string, dispatch: () => Promise<unknown>) => dispatch() }));
vi.mock('$lib/stores/auth', () => {
	const auth = writable({ token: 'token-a', projectId: 'project-a', userId: 'user-a', username: 'pieroot', canWrite: true });
	return { auth, canWrite: derived(auth, ($auth) => $auth.canWrite) };
});

import { t } from '$lib/i18n/ns/instance';
import { t as tr } from '$lib/i18n/ns/gpu-reservation';
import Page from '../+page.svelte';

function deferredSettings() {
	const settings = Promise.withResolvers<Record<string, unknown>>();
	mocks.get.mockImplementation((path: string) => {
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
		expect(await screen.findByRole('heading', { level: 1, name: tr('timeline.title') })).toBeTruthy();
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
});
