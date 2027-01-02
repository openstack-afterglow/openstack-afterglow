/** Credentials that end within this time are shown as expiring soon. */
export const EXPIRING_SOON_DAYS = 30;
const DAY_MS = 86_400_000;

export type CredentialExpiry = 'expired' | 'soon' | 'later' | 'none' | 'unknown';

/** Keystone answers in UTC and may leave the zone out; a browser would read that as local time. */
export function expiryTime(value: string | null | undefined): number | null {
	if (!value) return null;
	const zoned = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`;
	const time = Date.parse(zoned);
	return Number.isFinite(time) ? time : null;
}

export function credentialExpiry(value: string | null | undefined, now = Date.now()): CredentialExpiry {
	if (!value) return 'none';
	const time = expiryTime(value);
	// An unreadable time must not be presented as "never expires".
	if (time === null) return 'unknown';
	if (time <= now) return 'expired';
	return time - now <= EXPIRING_SOON_DAYS * DAY_MS ? 'soon' : 'later';
}
