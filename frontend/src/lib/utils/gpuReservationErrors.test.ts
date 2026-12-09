import { describe, expect, it } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-reservation';
import { reservationErrorText, withLocalizedReservationErrors } from './gpuReservationErrors';

describe('reservationErrorText', () => {
	it('localizes known reservation codes instead of exposing them', () => {
		const text = reservationErrorText(new ApiError(409, 'gpu_resident_window_taken'), 'fallback');
		expect(text).not.toContain('gpu_resident');
		expect(text).not.toBe('fallback');
	});

	it('explains the registry limit, missing key and unavailable booking key distinctly', () => {
		expect(reservationErrorText(new ApiError(409, 'gpu_ssh_key_limit_reached'), 'fallback')).toBe(t('error.gpu_ssh_key_limit_reached'));
		expect(reservationErrorText(new ApiError(404, 'gpu_ssh_key_not_found'), 'fallback')).toBe(t('error.gpu_ssh_key_not_found'));
		expect(reservationErrorText(new ApiError(422, 'gpu_reservation_key_unavailable'), 'fallback')).toBe(t('error.gpu_reservation_key_unavailable'));
	});

	it('hides unknown reservation codes behind a generic message but keeps other errors', () => {
		const generic = reservationErrorText(new ApiError(409, 'gpu_reservation_brand_new_code'), 'fallback');
		expect(generic).not.toContain('brand_new');
		expect(reservationErrorText(new ApiError(502, 'Bad gateway'), 'fallback')).toBe('Bad gateway');
		expect(reservationErrorText(new Error('boom'), 'fallback')).toBe('fallback');
	});
});

describe('withLocalizedReservationErrors', () => {
	it('rethrows with localized text so generic toasts never show the server code', async () => {
		const failure = withLocalizedReservationErrors(async () => {
			throw new ApiError(409, 'gpu_resident_window_taken', 'gpu_resident_window_taken');
		});
		await expect(failure).rejects.toMatchObject({ status: 409 });
		await expect(failure).rejects.not.toThrow(/gpu_resident/);
	});

	it('passes results and unrelated errors through untouched', async () => {
		await expect(withLocalizedReservationErrors(async () => 7)).resolves.toBe(7);
		const boom = new Error('boom');
		await expect(withLocalizedReservationErrors(async () => { throw boom; })).rejects.toBe(boom);
	});
});
