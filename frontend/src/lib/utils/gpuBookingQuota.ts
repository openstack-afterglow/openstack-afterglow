import { t } from '$lib/i18n/ns/gpu-reservation';
import { intlLocale } from '$lib/i18n/runtime.svelte';
import type { BookingQuotaUsage } from '$lib/types/gpuReservation';

export const BOOKING_QUOTA_PATH = '/api/v1/gpu-reservations/booking-quota';
export const BOOKING_QUOTA_SETTINGS_PATH = '/api/v1/gpu-reservations/settings/booking-quota';

export function quotaUsageText(used: number, limit: number): string {
	const format = new Intl.NumberFormat(intlLocale());
	const count = format.format(used);
	return t('quota.usage', { used: count, limit: format.format(limit) });
}

export type QuotaLevel = 'normal' | 'near' | 'full';

/** `near` once a quarter of the limit (at least one booking) or less is left. */
export function quotaLevel({ used, limit }: Pick<BookingQuotaUsage, 'used' | 'limit'>): QuotaLevel {
	if (used >= limit) return 'full';
	return used > 0 && limit - used <= Math.max(1, Math.floor(limit / 4)) ? 'near' : 'normal';
}

/** The short form for toolbars; the level is also said in words, not only shown by colour. */
export function quotaCompactText(quota: BookingQuotaUsage): string {
	const format = new Intl.NumberFormat(intlLocale());
	const count = t('quota.compact', { used: format.format(quota.used), limit: format.format(quota.limit) });
	const level = quotaLevel(quota);
	if (level === 'normal') return count;
	return `${count} · ${level === 'full' ? t('quota.reached') : t('quota.left', { count: format.format(quota.limit - quota.used) })}`;
}

export function quotaBlockedText(quota: BookingQuotaUsage): string | undefined {
	if (quota.used < quota.limit) return undefined;
	const date = (value: string) => new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value));
	const release = quota.next_release_at ? t('quota.nextRelease', { time: date(quota.next_release_at) }) : '';
	const status = quota.limit === 0 ? t('quota.disabled') : t('quota.full');
	const available = quota.next_available_at && quota.next_available_at !== quota.next_release_at
		? t('quota.nextAvailable', { time: date(quota.next_available_at) }) : '';
	return [status, release, available].filter(Boolean).join(' ');
}
