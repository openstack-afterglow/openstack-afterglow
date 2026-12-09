import { fromLocalDateTime } from './instanceUsage';

export const MAX_RESERVATION_MS = 48 * 60 * 60 * 1000;
export const MAX_HORIZON_MS = 14 * 24 * 60 * 60 * 1000;

export function nextQuarterHour(now = Date.now()): Date {
	const date = new Date(now + 60_000);
	date.setSeconds(0, 0);
	date.setMinutes(Math.ceil(date.getMinutes() / 15) * 15);
	return date;
}

/** Mirrors the server: start within 14 days and not in the past, end after start by at most 48 hours. */
export function reservationWindowInvalid(startsLocal: string, endsLocal: string, now = Date.now()): boolean {
	const start = fromLocalDateTime(startsLocal);
	const end = fromLocalDateTime(endsLocal);
	if (!start || !end) return true;
	const startMs = Date.parse(start);
	const endMs = Date.parse(end);
	return startMs < now || startMs > now + MAX_HORIZON_MS || endMs <= startMs || endMs - startMs > MAX_RESERVATION_MS;
}

const SSH_PUBLIC_KEY = /^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)|sk-ssh-ed25519@openssh\.com) [A-Za-z0-9+/]{16,1000}={0,2}(?: [^\r\n]{0,128})?$/;

/** One public-key line only; options such as command="..." are rejected exactly as the server does. */
export function isValidSshPublicKey(value: string): boolean {
	return SSH_PUBLIC_KEY.test(value.trim());
}
