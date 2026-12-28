import { describe, expect, it } from 'vitest';
import {
	ceilQuarterHour, defaultResidentSelection, extensionChoices, extensionEnd, floorQuarterHour,
	quarterHourInvalid, reservationWindowInvalid, selectResidentWindow, snapLocalQuarterHour, QUARTER_HOUR_MS,
} from './gpuReservationWindow';
import { toLocalDateTime } from './instanceUsage';

const at = (time: string) => Date.parse(`2027-03-14T${time}+09:00`);
const iso = (time: string) => new Date(at(time)).toISOString();

describe('quarter-hour bookings', () => {
	it('rounds to the grid on a KST clock', () => {
		expect(floorQuarterHour(at('10:14:59'))).toBe(at('10:00'));
		expect(ceilQuarterHour(at('10:00:01'))).toBe(at('10:15'));
		expect(ceilQuarterHour(at('10:15'))).toBe(at('10:15'));
	});

	it('suggests the next quarter, not the next whole hour', () => {
		expect(defaultResidentSelection(at('10:07')).start).toBe(at('10:15'));
	});

	it('drags a selection of a quarter hour', () => {
		expect(selectResidentWindow(at('10:14'), at('10:31'), at('09:00'), true)).toEqual({ start: at('10:15'), end: at('10:30') });
	});

	it('refuses times off the grid and lengths below a quarter hour', () => {
		expect(quarterHourInvalid(at('10:15'), at('10:30'))).toBe(false);
		expect(quarterHourInvalid(at('10:05'), at('11:00'))).toBe(true);
		expect(quarterHourInvalid(at('10:15'), at('10:15'))).toBe(true);
	});

	it('keeps the times of an older booking but not new ones off the grid', () => {
		const old = { starts_at: iso('10:07'), ends_at: iso('11:07') };
		expect(quarterHourInvalid(at('10:07'), at('11:07'), old)).toBe(false);
		expect(quarterHourInvalid(at('10:07'), at('12:00'), old)).toBe(false);
		expect(quarterHourInvalid(at('10:07'), at('10:15'), old)).toBe(true);
		expect(quarterHourInvalid(at('10:08'), at('11:07'), old)).toBe(true);
	});

	it('validates the form and snaps typed times', () => {
		const local = (time: string) => toLocalDateTime(iso(time));
		expect(reservationWindowInvalid(local('10:15'), local('10:30'), at('10:00'))).toBe(false);
		expect(reservationWindowInvalid(local('10:05'), local('10:30'), at('10:00'))).toBe(true);
		expect(snapLocalQuarterHour(local('10:08'))).toBe(local('10:15'));
		expect(snapLocalQuarterHour('')).toBe('');
	});

	it('extends on quarter hours only', () => {
		const options = { ends_at: iso('10:07'), latest_ends_at: iso('15:00'), extendable: true };
		expect(extensionChoices(options)[0].end).toBe(at('11:00'));
		expect(extensionEnd(toLocalDateTime(iso('10:15')), options)).toBe(at('10:07') + 8 * 60_000);
		expect(extensionEnd(toLocalDateTime(iso('10:20')), options)).toBeNull();
		expect(QUARTER_HOUR_MS).toBe(900_000);
	});
});
