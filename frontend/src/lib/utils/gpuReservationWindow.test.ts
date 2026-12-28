import { describe, expect, it } from 'vitest';
import { extensionChoices, extensionEnd, isValidSshPublicKey, MAX_RESERVATION_MS, nextQuarterHour, reservationWindowInvalid, selectResidentWindow } from './gpuReservationWindow';
import { toLocalDateTime } from './instanceUsage';

const NOW = Date.parse('2026-12-09T03:07:00Z');
// The booking times are on a quarter hour; NOW itself is not.
const local = (offsetMs: number) => toLocalDateTime(new Date(NOW - 7 * 60_000 + offsetMs).toISOString());
const HOUR = 3_600_000;

describe('reservationWindowInvalid', () => {
	it('accepts a future window up to 48 hours and rejects the boundaries', () => {
		expect(reservationWindowInvalid(local(HOUR), local(2 * HOUR), NOW)).toBe(false);
		expect(reservationWindowInvalid(local(HOUR), local(49 * HOUR), NOW)).toBe(false); // exactly 48 hours
		expect(reservationWindowInvalid(local(HOUR), local(50 * HOUR), NOW)).toBe(true);
		expect(reservationWindowInvalid(local(HOUR), local(HOUR), NOW)).toBe(true);
		expect(reservationWindowInvalid(local(-HOUR), local(HOUR), NOW)).toBe(true);
		expect(reservationWindowInvalid(local(15 * 24 * HOUR), local(15 * 24 * HOUR + HOUR), NOW)).toBe(true);
		expect(reservationWindowInvalid('', local(HOUR), NOW)).toBe(true);
	});
});

describe('nextQuarterHour', () => {
	it('rounds up to the next quarter and never returns the current minute', () => {
		const next = nextQuarterHour(Date.parse('2026-12-09T03:15:00Z'));
		expect(next.getMinutes() % 15).toBe(0);
		expect(next.getTime()).toBeGreaterThan(Date.parse('2026-12-09T03:15:00Z'));
	});
});

describe('resident timeline selection', () => {
	it('rounds a past start up to a non-past quarter and keeps a positive window', () => {
		const expectedStart = Date.parse('2026-12-09T03:15:00Z');
		expect(selectResidentWindow(NOW - HOUR, NOW - 60_000, NOW, true)).toEqual({
			start: expectedStart, end: expectedStart + 900_000,
		});
	});

	it('caps both forward and reverse drags without displacing the starting edge', () => {
		const anchor = Date.parse('2026-12-12T03:00:00Z');
		expect(selectResidentWindow(anchor, anchor + 72 * HOUR, NOW, true)).toEqual({ start: anchor, end: anchor + MAX_RESERVATION_MS });
		expect(selectResidentWindow(anchor, anchor - 72 * HOUR, NOW, true)).toEqual({ start: anchor - MAX_RESERVATION_MS, end: anchor });
	});
});

describe('isValidSshPublicKey', () => {
	const key = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPublicKeyMaterialForTestsOnly000000000000';
	it('accepts a single key line with an optional comment', () => {
		expect(isValidSshPublicKey(key)).toBe(true);
		expect(isValidSshPublicKey(`${key} me@laptop`)).toBe(true);
	});
	it('rejects options, extra lines, private keys and other algorithms', () => {
		expect(isValidSshPublicKey(`command="id" ${key}`)).toBe(false);
		expect(isValidSshPublicKey(`${key}\n${key}`)).toBe(false);
		expect(isValidSshPublicKey('-----BEGIN OPENSSH PRIVATE KEY-----')).toBe(false);
		expect(isValidSshPublicKey('ssh-dss AAAAB3NzaC1kc3MAAAA')).toBe(false);
	});
});

describe('extending a booking', () => {
	const at = (minutes: number, seconds = 0) => new Date(Date.UTC(2030, 0, 1, 10, minutes, seconds)).toISOString();
	const window = (latest: string, extendable = true) => ({ ends_at: at(0), latest_ends_at: latest, extendable });

	it('offers 1, 2 and 4 hours as far as they fit, and the latest end', () => {
		expect(extensionChoices(window(at(600))).map((choice) => choice.hours)).toEqual([1, 2, 4, null]);
		expect(extensionChoices(window(at(120))).map((choice) => choice.hours)).toEqual([1, 2]);
		expect(extensionChoices(window(at(30)))).toEqual([{ hours: null, end: Date.parse(at(30)) }]);
		expect(extensionChoices(window(at(0), false))).toEqual([]);
	});

	it('takes the last minute as the latest end itself and refuses anything else outside', () => {
		const latest = at(90, 42);
		expect(extensionEnd(toLocalDateTime(latest), window(latest))).toBe(Date.parse(latest));
		expect(extensionEnd(toLocalDateTime(at(60)), window(latest))).toBe(Date.parse(at(60)));
		for (const value of [toLocalDateTime(at(0)), toLocalDateTime(at(91)), '']) expect(extensionEnd(value, window(latest))).toBeNull();
	});
});
