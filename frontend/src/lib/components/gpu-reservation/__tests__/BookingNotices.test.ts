import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { get } from 'svelte/store';
import { t } from '$lib/i18n/ns/gpu-reservation';
import { BOOKING_POLL_MS, createBookingNotices, type BookingNotice } from '$lib/stores/bookingNotices';
import BookingNoticeHarness from './BookingNoticeHarness.svelte';

const copyText = vi.hoisted(() => vi.fn());
vi.mock('$lib/utils/clipboard', () => ({ copyText }));
const alice = { user: 'alice', session: 'session-a' };
const bob = { user: 'bob', session: 'session-b' };
const command = 'ssh alice@203.0.113.5';
const row = (id: string, overrides: Partial<BookingNotice> = {}): BookingNotice => ({
	reservation_id: id, starts_at: new Date(Date.now() - 1_000).toISOString(),
	ends_at: new Date(Date.now() + 120_000).toISOString(), gpu_profile: 'H100', gpu_count: 2,
	compute: { vcpus: 16, ram_mb: 32768 }, ssh_command: command, vpn_required: false, ...overrides,
});

beforeEach(() => localStorage.clear());
afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); });

it('uses one feed for the badge and card, offers SSH only when ready and dismisses one booking', async () => {
	copyText.mockResolvedValueOnce(true).mockResolvedValueOnce(false);
	const load = vi.fn(async () => ({ items: [row('ready', { vpn_required: true }), row('waiting', { ssh_command: null })] }));
	const feed = createBookingNotices(load);
	const view = render(BookingNoticeHarness, { feed });
	expect(screen.queryByRole('region', { name: t('notice.title') })).toBeNull();
	feed.setOwner(alice);
	const card = await screen.findByRole('region', { name: t('notice.title') });
	expect(load).toHaveBeenCalledTimes(1);
	expect(screen.getByRole('link', { name: t('notice.badge', { count: '2' }) }).getAttribute('href')).toBe('/dashboard#booking-notices');
	const [ready, waiting] = within(card).getAllByRole('listitem');
	expect(ready.querySelectorAll('time')).toHaveLength(2);
	expect(within(ready).getByText(/H100.*16.*32/)).toBeTruthy();
	expect(within(ready).getByText(t('notice.vpn'))).toBeTruthy();
	expect(within(ready).getByText(command)).toBeTruthy();
	expect(within(waiting).getByText(t('notice.pending'))).toBeTruthy();
	expect(within(waiting).getAllByRole('button')).toHaveLength(1);
	const copy = within(ready).getAllByRole('button')[0];
	await fireEvent.click(copy);
	expect(copyText).toHaveBeenCalledWith(command);
	await within(ready).findByText(t('access.copied'));
	await fireEvent.click(copy);
	await within(ready).findByText(t('access.copyFailed'));
	await fireEvent.click(within(waiting).getByRole('button'));
	await waitFor(() => expect(document.activeElement).toBe(within(card).getByRole('heading')));
	expect(within(card).getAllByRole('listitem')).toHaveLength(1);
	expect(screen.getByRole('link', { name: t('notice.badge', { count: '1' }) })).toBeTruthy();
	await fireEvent.click(within(ready).getAllByRole('button')[1]);
	await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('main')));
	expect(screen.queryByRole('link')).toBeNull();
	feed.setOwner(null);
	view.unmount();
});

it('reuses per-booking dismissals on a fresh session but never across users', async () => {
	const feed = createBookingNotices(async () => ({ items: [row('one'), row('two')] }));
	feed.setOwner(alice);
	await Promise.resolve();
	feed.dismiss('one');
	feed.setOwner(null);
	feed.setOwner({ ...alice, session: 'new-login' });
	await Promise.resolve();
	expect(get(feed.visible).map(row => row.reservation_id)).toEqual(['two']);
	feed.setOwner(bob);
	await Promise.resolve();
	expect(get(feed.visible)).toHaveLength(2);
	feed.setOwner(null);
});

it('aborts and fences the previous owner even if its aborted response arrives late', async () => {
	let complete!: (data: { items: BookingNotice[] }) => void;
	const load = vi.fn<(signal: AbortSignal) => Promise<{ items: BookingNotice[] }>>()
		.mockImplementationOnce(() => new Promise(resolve => { complete = resolve; }))
		.mockResolvedValueOnce({ items: [row('bob')] });
	const feed = createBookingNotices(load);
	feed.setOwner(alice);
	const oldSignal = load.mock.calls[0][0];
	feed.setOwner(null);
	feed.setOwner(bob);
	expect(oldSignal.aborted).toBe(true);
	complete({ items: [row('alice')] });
	await Promise.resolve();
	expect(get(feed.visible).map(row => row.reservation_id)).toEqual(['bob']);
	feed.setOwner(null);
	expect(get(feed.visible)).toEqual([]);
});

it('polls gently only while visible and removes an ended booking between polls', async () => {
	vi.useFakeTimers();
	let visibility: DocumentVisibilityState = 'visible';
	vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility);
	const load = vi.fn(async () => ({ items: [row('short', { ends_at: new Date(Date.now() + 10_000).toISOString() })] }));
	const feed = createBookingNotices(load);
	const stop = feed.start();
	feed.setOwner(alice);
	await Promise.resolve();
	await feed.refresh();
	expect(load).toHaveBeenCalledTimes(1);
	expect(get(feed.visible)).toHaveLength(1);
	await vi.advanceTimersByTimeAsync(10_000);
	expect(get(feed.visible)).toHaveLength(0);
	visibility = 'hidden';
	await vi.advanceTimersByTimeAsync(BOOKING_POLL_MS * 2);
	expect(load).toHaveBeenCalledTimes(1);
	visibility = 'visible';
	document.dispatchEvent(new Event('visibilitychange'));
	expect(load).toHaveBeenCalledTimes(2);
	stop();
	await vi.advanceTimersByTimeAsync(BOOKING_POLL_MS * 2);
	expect(load).toHaveBeenCalledTimes(2);
	expect(get(feed.visible)).toEqual([]);
});


it.each(['project', 'domain'] as const)('drops connection data when the %s changes in the same session', async field => {
	let complete!: (data: { items: BookingNotice[] }) => void;
	const load = vi.fn<(signal: AbortSignal) => Promise<{ items: BookingNotice[] }>>()
		.mockImplementationOnce(() => new Promise(resolve => { complete = resolve; }))
		.mockResolvedValueOnce({ items: [row('current-scope')] });
	const feed = createBookingNotices(load);
	const owner = { ...alice, project: 'project-a', domain: 'domain-a' };
	feed.setOwner(owner);
	feed.setOwner({ ...owner, [field]: 'next' });
	expect(load).toHaveBeenCalledTimes(2);
	expect(load.mock.calls[0][0].aborted).toBe(true);
	expect(get(feed.current)).toEqual([]);
	complete({ items: [row('previous-scope')] });
	await Promise.resolve();
	expect(get(feed.current).map(item => item.reservation_id)).toEqual(['current-scope']);
	feed.setOwner(null);
});

it('withdraws an early-only command at the compute boundary without hiding the booking', async () => {
	vi.useFakeTimers();
	const now = Date.now();
	const startsAt = new Date(now + 20_000).toISOString();
	const feed = createBookingNotices(async () => ({ items: [row('early', {
		starts_at: startsAt,
		access: { user: 'alice', host: '203.0.113.5', command },
		login_window: {
			requested_start: new Date(now - 1000).toISOString(), starts_at: new Date(now).toISOString(),
			ends_at: startsAt, phase: 'pre', pre_limit: null, post_available: false,
		},
	})] }));
	feed.setOwner(alice);
	await Promise.resolve();
	expect(get(feed.current)[0].access?.command).toBe(command);
	await vi.advanceTimersByTimeAsync(20_000);
	expect(get(feed.current)[0]).toMatchObject({ reservation_id: 'early', ssh_command: null, access: null });
	feed.setOwner(null);
});

it('keeps an ended booking and its command while login is open for copying files, and no longer', async () => {
	vi.useFakeTimers();
	const now = Date.now();
	const until = new Date(now + 20_000).toISOString();
	const feed = createBookingNotices(async () => ({ items: [row('ended', {
		ends_at: new Date(now - 1000).toISOString(),
		access: { user: 'alice', host: '203.0.113.5', command },
		login_window: {
			requested_start: new Date(now - 9000).toISOString(), starts_at: new Date(now - 1000).toISOString(),
			ends_at: until, phase: 'post', pre_limit: null, post_available: true,
		},
	})] }));
	feed.setOwner(alice);
	await Promise.resolve();
	expect(get(feed.current)[0].access?.command).toBe(command);
	await vi.advanceTimersByTimeAsync(20_000);
	expect(get(feed.current)).toEqual([]);
	feed.setOwner(null);
});
