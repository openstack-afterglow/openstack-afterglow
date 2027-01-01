import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { writable } from 'svelte/store';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-reservation';
import type { GpuReservation, ReservationExtensionOptions } from '$lib/types/gpuReservation';
import { fromLocalDateTime, toLocalDateTime } from '$lib/utils/instanceUsage';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: { get, post }, ApiError: class ApiError extends Error {} }));
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'test-token', projectId: 'test-project', userId: 'test-user' }),
	canWrite: writable(true),
}));

import GpuAccessPanel from '../GpuAccessPanel.svelte';
import GpuBookingExtension from '../GpuBookingExtension.svelte';

const HOUR = 3_600_000;
const NOW = Math.floor(Date.now() / 300_000) * 300_000;
const iso = (offset: number) => new Date(NOW + offset).toISOString();
const PATH = '/api/v1/gpu-reservations/res-own/extension';
const time = (value: string | number) => new Intl.DateTimeFormat('ko', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }).format(new Date(value));

function booking(overrides: Partial<GpuReservation> = {}): GpuReservation {
	return {
		reservation_id: 'res-own', mode: 'resident', resident_id: 'lane-1', gpu_profile: 'H100', gpu_count: 1,
		starts_at: iso(-HOUR), ends_at: iso(HOUR), note: null, status: 'active', revision: 'b'.repeat(32), instance_id: 'srv-1',
		instance_request: null, last_error_code: null, running_after_end: false, can_manage: true,
		access: { user: 'alice', host: '203.0.113.7', command: 'ssh alice@203.0.113.7' }, extension: null, ...overrides,
	};
}

function options(overrides: Partial<ReservationExtensionOptions> = {}): ReservationExtensionOptions {
	return {
		reservation_id: 'res-own', starts_at: iso(-HOUR), ends_at: iso(HOUR), latest_ends_at: iso(4 * HOUR), limit: 'next_booking',
		max_hours: 48, extendable: true, blocked_code: null, extension: null, ...overrides,
	};
}

const button = (name: string) => screen.getByRole<HTMLButtonElement>('button', { name });
const input = () => document.querySelector<HTMLInputElement>('input[type="datetime-local"]')!;

async function openDialog(first: ReservationExtensionOptions) {
	get.mockResolvedValue(first);
	const onextended = vi.fn();
	render(GpuBookingExtension, { props: { reservation: booking(), now: NOW, onextended } });
	expect(get).not.toHaveBeenCalled();
	await fireEvent.click(button(t('extend.action')));
	await screen.findByText(time(first.ends_at));
	return onextended;
}

beforeEach(() => { get.mockReset(); post.mockReset(); });
afterEach(() => { vi.useRealTimers(); });

describe('GpuBookingExtension', () => {
	it('shows both ends and why, and offers only what fits', async () => {
		await openDialog(options());
		expect(get.mock.calls[0][0]).toBe(PATH);
		expect(screen.getByText(time(iso(4 * HOUR)))).toBeTruthy();
		expect(screen.getByText(t('extend.limit.next_booking'))).toBeTruthy();
		expect(button(`+${t('reserve.hours', { hours: 1 })}`).getAttribute('aria-pressed')).toBe('true');
		expect(button(`+${t('reserve.hours', { hours: 2 })}`)).toBeTruthy();
		expect(screen.queryByRole('button', { name: `+${t('reserve.hours', { hours: 4 })}` })).toBeNull();
		expect(button(t('extend.latest'))).toBeTruthy();
	});

	it('sends the new end, never a duration, and does not call a waiting extension complete', async () => {
		const onextended = await openDialog(options());
		const extension = { state: 'pending', access_until: iso(HOUR), error_code: null } as const;
		post.mockResolvedValue(booking({ ends_at: iso(3 * HOUR), extension }));
		await fireEvent.click(button(`+${t('reserve.hours', { hours: 2 })}`));
		await fireEvent.click(button(t('extend.submit', { time: time(iso(3 * HOUR)) })));
		expect(post.mock.calls).toEqual([[PATH, { ends_at: iso(3 * HOUR) }, 'test-token', 'test-project']]);
		await screen.findByText(t('extend.pending', { time: time(iso(3 * HOUR)), until: time(iso(HOUR)) }));
		expect(screen.queryByText(t('extend.done', { time: time(iso(3 * HOUR)) }))).toBeNull();
		await waitFor(() => expect(onextended).toHaveBeenCalled());
	});

	it('asks again until the instance has confirmed', async () => {
		vi.useFakeTimers();
		const extension = { state: 'pending', access_until: iso(HOUR), error_code: 'gpu_resident_management_ssh_unavailable' } as const;
		get.mockResolvedValue(options({ ends_at: iso(3 * HOUR), extension }));
		const onextended = vi.fn();
		const reservation = booking({ ends_at: iso(3 * HOUR), extension });
		const view = render(GpuBookingExtension, { props: { reservation, now: NOW, onextended } });
		await vi.advanceTimersByTimeAsync(5000);
		expect(get).toHaveBeenCalledTimes(1);
		expect(onextended).not.toHaveBeenCalled();
		get.mockResolvedValue(options({ ends_at: iso(3 * HOUR), extension: { state: 'applied', access_until: iso(3 * HOUR), error_code: null } }));
		await vi.advanceTimersByTimeAsync(5000);
		expect(screen.getByText(t('extend.done', { time: time(iso(3 * HOUR)) }))).toBeTruthy();
		expect(onextended).toHaveBeenCalledTimes(1);
		await vi.advanceTimersByTimeAsync(20_000);
		expect(get).toHaveBeenCalledTimes(2);
		view.unmount();
	});

	it('says that new logins do not work once the earlier end has passed', () => {
		const extension = { state: 'pending', access_until: iso(-60_000), error_code: null } as const;
		render(GpuBookingExtension, { props: { reservation: booking({ ends_at: iso(HOUR), extension }), now: NOW } });
		expect(screen.getByText(t('extend.pendingClosed', { time: time(iso(HOUR)) }))).toBeTruthy();
	});

	it('explains a refusal, keeps the choice and shows the new limit', async () => {
		await openDialog(options());
		post.mockRejectedValue(new ApiError(409, 'gpu_resident_window_taken'));
		get.mockResolvedValue(options({ latest_ends_at: iso(2 * HOUR) }));
		await fireEvent.click(button(`+${t('reserve.hours', { hours: 2 })}`));
		await fireEvent.click(button(t('extend.submit', { time: time(iso(3 * HOUR)) })));
		await screen.findByText(t('error.gpu_resident_window_taken'));
		await screen.findByText(time(iso(2 * HOUR)));
		expect(input().value).toBe(toLocalDateTime(iso(3 * HOUR)));
		expect(button(t('extend.action')).disabled).toBe(true);
	});

	it('sends the same end again after a lost reply', async () => {
		await openDialog(options());
		post.mockRejectedValueOnce(new TypeError('network')).mockResolvedValueOnce(booking({ ends_at: iso(2 * HOUR) }));
		await fireEvent.click(button(t('extend.submit', { time: time(iso(2 * HOUR)) })));
		await waitFor(() => expect(button(t('extend.submit', { time: time(iso(2 * HOUR)) })).disabled).toBe(false));
		await fireEvent.click(button(t('extend.submit', { time: time(iso(2 * HOUR)) })));
		await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
		expect(post.mock.calls[0][1]).toEqual(post.mock.calls[1][1]);
	});

	it('accepts a manual time up to the latest end only', async () => {
		await openDialog(options());
		await fireEvent.input(input(), { target: { value: toLocalDateTime(iso(5 * HOUR)) } });
		expect(screen.getByText(t('extend.invalid', { time: time(iso(4 * HOUR)) }))).toBeTruthy();
		expect(button(t('extend.action')).disabled).toBe(true);
		const manual = toLocalDateTime(iso(1.5 * HOUR));
		await fireEvent.input(input(), { target: { value: manual } });
		post.mockResolvedValue(booking());
		await fireEvent.keyDown(input(), { key: 'Enter' });
		expect(post.mock.calls[0][1]).toEqual({ ends_at: new Date(fromLocalDateTime(manual)!).toISOString() });
	});

	it('says why nothing is possible', async () => {
		await openDialog(options({ latest_ends_at: iso(HOUR), extendable: false, blocked_code: 'gpu_resident_window_taken' }));
		expect(screen.getByText(`${t('extend.impossible')} ${t('extend.limit.next_booking')}`)).toBeTruthy();
		expect(input()).toBeNull();
	});

	it('is offered only for an own booking in use', async () => {
		const props = { statusLabel: (value: string) => value, now: NOW, onextended: vi.fn() };
		const view = render(GpuAccessPanel, { props: { ...props, reservation: booking() } });
		expect(button(t('extend.action'))).toBeTruthy();
		for (const row of [booking({ status: 'scheduled' }), booking({ ends_at: iso(-1) }), booking({ can_manage: false })]) {
			await view.rerender({ ...props, reservation: row });
			expect(screen.queryByRole('button', { name: t('extend.action') })).toBeNull();
		}
	});
});
