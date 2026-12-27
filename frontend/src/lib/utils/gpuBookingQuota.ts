import { t } from '$lib/i18n/ns/gpu-reservation';
import { intlLocale } from '$lib/i18n/runtime.svelte';
import type { BookingQuotaUsage } from '$lib/types/gpuReservation';

export const BOOKING_QUOTA_PATH = '/api/v1/gpu-reservations/booking-quota';
export const BOOKING_QUOTA_SETTINGS_PATH = '/api/v1/gpu-reservations/settings/booking-quota';

export function quotaUsageText(used: number, limit: number | null): string {
	const format = new Intl.NumberFormat(intlLocale());
	const count = format.format(used);
	return limit === null ? t('quota.unlimitedUsage', { used: count }) : t('quota.usage', { used: count, limit: format.format(limit) });
}

export function quotaBlockedText(quota: BookingQuotaUsage): string | undefined {
	if (quota.limit === null || quota.used < quota.limit) return undefined;
	const date = (value: string) => new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value));
	const release = quota.next_release_at ? t('quota.nextRelease', { time: date(quota.next_release_at) }) : '';
	const status = quota.limit === 0 ? t('quota.disabled') : t('quota.full');
	const available = quota.next_available_at && quota.next_available_at !== quota.next_release_at
		? t('quota.nextAvailable', { time: date(quota.next_available_at) }) : '';
	return [status, release, available].filter(Boolean).join(' ');
}
