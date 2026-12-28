import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { expect, it, vi } from 'vitest';
import { writable } from 'svelte/store';
import { t } from '$lib/i18n/ns/gpu-reservation';
import { t as ti } from '$lib/i18n/ns/instance';

const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: { get, put } }));
vi.mock('$lib/api/mutations', () => ({ apiMut: (_label: string, run: () => Promise<unknown>) => run() }));
vi.mock('$lib/stores/auth', () => ({ auth: writable({ token: 'mock-scope', projectId: 'lab-project' }) }));

import GpuBookingAccessWindowSettings from '../GpuBookingAccessWindowSettings.svelte';

it('shows post access is unavailable, validates minutes and saves the domain policy', async () => {
	get.mockResolvedValue({ pre_enabled: true, pre_minutes: 15, post_enabled: true, post_minutes: 15, post_available: false });
	put.mockResolvedValue({});
	render(GpuBookingAccessWindowSettings);
	await screen.findByText(t('loginWindow.postUnavailable'));
	const [pre, post] = screen.getAllByRole('textbox');
	const save = screen.getByRole('button', { name: ti('gpuReservation.save') });
	await fireEvent.input(pre, { target: { value: '121' } });
	await fireEvent.click(save);
	await screen.findByText(t('loginWindow.invalid'));
	expect(put).not.toHaveBeenCalled();
	await fireEvent.input(pre, { target: { value: '0' } });
	await fireEvent.input(post, { target: { value: '120' } });
	await fireEvent.click(save);
	await waitFor(() => expect(put).toHaveBeenCalledWith('/api/v1/gpu-reservations/settings/booking-access-window', {
		pre_enabled: true, pre_minutes: 0, post_enabled: true, post_minutes: 120,
	}, 'mock-scope', 'lab-project'));
});
