import { describe, expect, it } from 'vitest';
import { isTransitional } from '../instanceStatus';

describe('Nova transition polling eligibility', () => {
	it.each([
		['ACTIVE', 'powering-off'],
		['SHUTOFF', 'powering-on'],
		['build', null],
		['MIGRATING', null],
		['REVERT_RESIZE', null],
		['VERIFY_RESIZE', 'resize_confirming'],
	])('polls %s with task %s', (status, task) => {
		expect(isTransitional(status, task)).toBe(true);
	});

	it.each([
		['ACTIVE', null],
		['SHUTOFF', ''],
		['SHELVED_OFFLOADED', null],
		['VERIFY_RESIZE', null],
		['ERROR', 'deleting'],
		['DELETED', null],
	])('leaves %s with task %s at normal cadence', (status, task) => {
		expect(isTransitional(status, task)).toBe(false);
	});
});
