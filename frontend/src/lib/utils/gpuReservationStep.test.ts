import { describe, expect, it } from 'vitest';
import {
	ceilToStep, defaultResidentSelection, extensionChoices, extensionEnd, floorToStep,
	reservationStepInvalid, reservationWindowInvalid, selectResidentWindow, snapLocalToStep, RESERVATION_STEP_MS,
} from './gpuReservationWindow';
import { toLocalDateTime } from './instanceUsage';

const at = (time: string) => Date.parse(`2027-03-14T${time}+09:00`);
const iso = (time: string) => new Date(at(time)).toISOString();

describe('five-minute bookings', () => {
	it('rounds to the grid on a KST clock', () => {
		expect(floorToStep(at('10:09:59'))).toBe(at('10:05'));
		expect(ceilToStep(at('10:00:01'))).toBe(at('10:05'));
		expect(ceilToStep(at('10:15'))).toBe(at('10:15'));
	});

	it('suggests a near start that leaves a whole step to fill in the form', () => {
		expect(defaultResidentSelection(at('10:07')).start).toBe(at('10:15'));
		expect(defaultResidentSelection(at('10:05')).start).toBe(at('10:10'));
		expect(defaultResidentSelection(at('10:04:59')).start).toBe(at('10:10'));
	});

	it('drags a selection of one step', () => {
		expect(selectResidentWindow(at('10:04'), at('10:11'), at('09:00'), true)).toEqual({ start: at('10:05'), end: at('10:10') });
	});

	it('refuses times off the grid and lengths below one step', () => {
		expect(reservationStepInvalid(at('10:05'), at('10:10'))).toBe(false);
		expect(reservationStepInvalid(at('10:04'), at('11:00'))).toBe(true);
		expect(reservationStepInvalid(at('10:15'), at('10:15'))).toBe(true);
	});

	it('keeps the times of an older booking but not new ones off the grid', () => {
		const old = { starts_at: iso('10:07'), ends_at: iso('11:07') };
		expect(reservationStepInvalid(at('10:07'), at('11:07'), old)).toBe(false);
		expect(reservationStepInvalid(at('10:07'), at('12:00'), old)).toBe(false);
		expect(reservationStepInvalid(at('10:07'), at('10:10'), old)).toBe(true);
		expect(reservationStepInvalid(at('10:08'), at('11:07'), old)).toBe(true);
	});

	it('validates the form and snaps typed times', () => {
		const local = (time: string) => toLocalDateTime(iso(time));
		expect(reservationWindowInvalid(local('10:05'), local('10:10'), at('10:00'))).toBe(false);
		expect(reservationWindowInvalid(local('10:04'), local('10:30'), at('10:00'))).toBe(true);
		expect(snapLocalToStep(local('10:08'))).toBe(local('10:10'));
		expect(snapLocalToStep('')).toBe('');
	});

	it('extends on booking steps only', () => {
		const options = { ends_at: iso('10:07'), latest_ends_at: iso('15:00'), extendable: true };
		expect(extensionChoices(options)[0].end).toBe(at('11:05'));
		expect(extensionEnd(toLocalDateTime(iso('10:10')), options)).toBe(at('10:10'));
		expect(extensionEnd(toLocalDateTime(iso('10:12')), options)).toBeNull();
		expect(RESERVATION_STEP_MS).toBe(300_000);
	});
});
