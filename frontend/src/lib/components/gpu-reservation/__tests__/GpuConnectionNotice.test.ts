import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { auth } from '$lib/stores/auth';
import { createBookingNotices, type BookingNotice } from '$lib/stores/bookingNotices';
import { t } from '$lib/i18n/ns/gpu-reservation';
import { t as tc } from '$lib/i18n/ns/common';
import { t as to } from '$lib/i18n/ns/gpu-operations';
import Harness from './ConnectionNoticeHarness.svelte';

const read = vi.fn<() => Promise<{ items: BookingNotice[] }>>();
let feed: ReturnType<typeof createBookingNotices>;
const initial = get(auth);
const access = { user: 'researcher', host: '203.0.113.5', command: 'ssh researcher@203.0.113.5' };
const item = { reservation_id: 'ready', starts_at: '2000-01-01T00:00:00Z', gpu_count: 1, compute: null, ssh_command: access.command, ends_at: '2099-01-01T00:00:00Z', gpu_profile: 'GPU A', access, vpn_required: true };

beforeEach(() => {
	vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible');
	auth.set({ ...initial, token: 'test', projectId: 'project', userId: 'user', sessionId: 'session' });
	sessionStorage.clear();
	read.mockReset().mockResolvedValue({ items: [item,
		{ ...item, reservation_id: 'ready-two', gpu_profile: 'GPU B' },
		{ ...item, reservation_id: 'not-yet', access: null, gpu_profile: 'GPU C' },
		{ ...item, reservation_id: 'expired', ends_at: '2000-01-01T00:00:00Z' },
	] });
	feed = createBookingNotices(read);
	feed.setOwner({ user: 'user', session: 'session' });
});
afterEach(() => { cleanup(); feed.setOwner(null); localStorage.clear(); auth.set(initial); vi.restoreAllMocks(); });

it('lists only ready, unexpired bookings and exposes SSH fields and VPN guidance after Connect', async () => {
	render(Harness, { feed });
	expect(await screen.findByText(t('notice.ready', { count: 2 }))).toBeTruthy();
	expect(screen.queryByText(access.command)).toBeNull();
	await fireEvent.click(screen.getByRole('button', { name: t('notice.connect') }));
	expect(screen.getAllByText(access.command)).toHaveLength(2);
	expect(screen.getAllByText(to('vpn.thisBooking'))).toHaveLength(2);
	expect(screen.getAllByRole('button', { name: t('notice.copyIp') })).toHaveLength(2);
	expect(screen.queryByText('GPU C')).toBeNull();
});

it('stays closed for this sign-in after closing and returns at the next one', async () => {
	const first = render(Harness, { feed });
	await fireEvent.click(await screen.findByRole('button', { name: tc('toast.dismiss') }));
	first.unmount();
	render(Harness, { feed });
	await fireEvent.click(await screen.findByRole('button', { name: t('access.title') }));
	expect(screen.getAllByText(access.host)).toHaveLength(2);
	expect(screen.queryByText(t('notice.ready', { count: 2 }))).toBeNull();
	auth.set({ ...get(auth), sessionId: 'next-sign-in' });
	expect(await screen.findByText(t('notice.ready', { count: 2 }))).toBeTruthy();
});

it('keeps a booking dismissed on the dashboard reachable here and reads again on entry', async () => {
	render(Harness, { feed }).unmount();
	await Promise.resolve();
	feed.dismiss('ready');
	const reads = read.mock.calls.length;
	render(Harness, { feed });
	expect(await screen.findByText(t('notice.ready', { count: 2 }))).toBeTruthy();
	expect(read.mock.calls.length).toBe(reads + 1);
});

it('returns keyboard focus to the way back in after closing the notice and the details', async () => {
	render(Harness, { feed });
	await fireEvent.click(await screen.findByRole('button', { name: tc('toast.dismiss') }));
	const entry = () => screen.getByRole('button', { name: t('access.title') });
	await waitFor(() => expect(document.activeElement).toBe(entry()));
	await fireEvent.click(entry());
	await fireEvent.click(screen.getByRole('button', { name: t('access.close') }));
	await waitFor(() => expect(document.activeElement).toBe(entry()));
});
