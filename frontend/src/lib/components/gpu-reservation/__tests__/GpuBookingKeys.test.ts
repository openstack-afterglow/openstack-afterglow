import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { writable } from 'svelte/store';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-reservation';
import { t as ti } from '$lib/i18n/ns/instance';
import type { GpuReservation, ReservationSshAccess } from '$lib/types/gpuReservation';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: { get, post }, ApiError: class ApiError extends Error {} }));
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'test-value', projectId: 'test-project', userId: 'test-user' }),
	canWrite: writable(true),
}));

import GpuBookingKeys from '../GpuBookingKeys.svelte';

const NOW = Date.now();
const PATH = '/api/v1/gpu-reservations/res-own';
const PASTED = `ssh-ed25519 AAAAC3NzaC1lZDI1NTE5${'A'.repeat(48)}`;
const first = { key_type: 'ssh-ed25519', fingerprint: 'SHA256:first' };
const second = { key_type: 'ssh-ed25519', fingerprint: 'SHA256:second', added: { source: 'pasted' as const, added_at: new Date(NOW).toISOString() } };

function booking(ssh: Partial<ReservationSshAccess> = {}, overrides: Partial<GpuReservation> = {}): GpuReservation {
	return {
		reservation_id: 'res-own', mode: 'resident', resident_id: 'lane-1', gpu_profile: 'H100', gpu_count: 1,
		starts_at: new Date(NOW - 3_600_000).toISOString(), ends_at: new Date(NOW + 3_600_000).toISOString(), note: null, status: 'active',
		revision: 'r', instance_id: null, instance_request: null, last_error_code: null, running_after_end: false, can_manage: true, access: null,
		ssh_access: { method: 'key', keys: [first], ...ssh }, ...overrides,
	};
}

const button = (name: string) => screen.getByRole<HTMLButtonElement>('button', { name });
const registeredKeys = [{ key_id: 'k1', key_type: 'ssh-ed25519', fingerprint: 'SHA256:saved', comment: 'laptop', created_at: '' }];

function mount(reservation = booking()) {
	const onchanged = vi.fn();
	render(GpuBookingKeys, { props: { reservation, keypairs: [], registeredKeys, now: NOW, onchanged } });
	return onchanged;
}

async function paste(value: string) {
	await fireEvent.click(button(t('bookingKeys.add')));
	await fireEvent.input(screen.getByRole('textbox'), { target: { value } });
	await fireEvent.click(screen.getByRole('checkbox', { name: t('keys.savePasted') }));
	await fireEvent.click(button(t('bookingKeys.submit')));
}

beforeEach(() => { get.mockReset(); post.mockReset(); });
afterEach(() => { vi.useRealTimers(); });

describe('GpuBookingKeys', () => {
	it('adds a pasted key and calls it installed only when the server says so', async () => {
		vi.useFakeTimers({ shouldAdvanceTime: true });
		const onchanged = mount();
		expect(screen.getByText('ssh-ed25519 SHA256:first')).toBeTruthy();
		post.mockResolvedValue(booking({ keys: [first, second], update: { state: 'pending', error_code: null } }));
		await paste(PASTED);
		await waitFor(() => expect(screen.getByText(t('bookingKeys.pending'))).toBeTruthy());
		expect(post.mock.calls).toEqual([[`${PATH}/keys`, { ssh_public_key: PASTED }, 'test-value', 'test-project']]);
		expect(screen.getByText('ssh-ed25519 SHA256:second')).toBeTruthy();
		expect(onchanged).toHaveBeenCalledOnce();
		expect(screen.queryByText(t('bookingKeys.applied'))).toBeNull();

		get.mockResolvedValue(booking({ keys: [first, second], update: { state: 'pending', error_code: 'gpu_resident_management_ssh_unavailable' } }));
		await vi.advanceTimersByTimeAsync(3100);
		const reason = t('error.gpu_resident_management_ssh_unavailable');
		await waitFor(() => expect(screen.getByText(t('bookingKeys.failed', { reason }))).toBeTruthy());

		get.mockResolvedValue(booking({ keys: [first, second], update: { state: 'applied', error_code: null } }));
		await vi.advanceTimersByTimeAsync(3100);
		await waitFor(() => expect(screen.getByText(t('bookingKeys.applied'))).toBeTruthy());
		const asked = get.mock.calls.length;
		await vi.advanceTimersByTimeAsync(10_000);
		expect(get.mock.calls.length).toBe(asked);
	});

	it('takes a saved key or a GitHub account as the registration form does', async () => {
		mount();
		post.mockResolvedValue(booking());
		get.mockResolvedValue({ accounts: [] });
		await fireEvent.click(button(t('bookingKeys.add')));
		await fireEvent.click(screen.getByRole('radio', { name: t('keys.title') }));
		await fireEvent.click(button(t('bookingKeys.submit')));
		await waitFor(() => expect(post.mock.calls[0]?.[1]).toEqual({ key_id: 'k1' }));
		await fireEvent.click(await screen.findByRole('button', { name: t('bookingKeys.add') }));
		await fireEvent.click(screen.getByRole('radio', { name: ti('gpuReservation.github') }));
		expect(button(t('bookingKeys.submit')).disabled).toBe(true);
		await fireEvent.input(screen.getByRole('textbox'), { target: { value: 'octocat' } });
		await fireEvent.click(button(t('bookingKeys.submit')));
		await waitFor(() => expect(post.mock.calls[1]?.[1]).toEqual({ github_username: 'octocat' }));
	});

	it('refuses text that is no public key and keeps the input after a refusal of the server', async () => {
		mount();
		await paste('-----BEGIN OPENSSH');
		expect(post).not.toHaveBeenCalled();
		expect(screen.getByText(t('reserve.publicKeyInvalid'))).toBeTruthy();
		post.mockRejectedValue(new ApiError(409, 'gpu_booking_key_limit'));
		await fireEvent.input(screen.getByRole('textbox'), { target: { value: PASTED } });
		await fireEvent.click(button(t('bookingKeys.submit')));
		await waitFor(() => expect(screen.getByText(t('error.gpu_booking_key_limit'))).toBeTruthy());
		expect(screen.getByRole<HTMLTextAreaElement>('textbox').value).toBe(PASTED);
	});

	it('never holds up the form around it and says when the key follows with the access', async () => {
		mount(booking({ keys: [first, second], update: { state: 'scheduled', error_code: null } }, { status: 'scheduled' }));
		expect(screen.getByText(t('bookingKeys.scheduled'))).toBeTruthy();
		await fireEvent.click(button(t('bookingKeys.add')));
		expect(document.querySelectorAll('[required]')).toHaveLength(0);
	});
});
