import { describe, expect, it } from 'vitest';
import { decodeBookingQuota } from '$lib/api/errors';
import { quotaBlockedText, quotaUsageText } from './gpuBookingQuota';

const detail = { code: 'gpu_booking_quota_exceeded', used: 4, limit: 4, next_release_at: '2027-01-02T03:00:00+00:00', next_available_at: '2027-01-02T03:00:00+00:00' };

describe('booking quota text', () => {
	it('decodes only our refusal and names usage, limit and the next release', () => {
		const quota = decodeBookingQuota({ detail });
		expect(quota).toBeDefined();
		expect(quotaUsageText(4, 4)).toContain('4');
		expect(quotaBlockedText(quota!)).toContain('2027');
		expect(decodeBookingQuota({ detail: { ...detail, code: 'other' } })).toBeUndefined();
		expect(decodeBookingQuota({ detail: { ...detail, limit: null } })).toBeUndefined();
	});

	it('is silent below the limit', () => {
		expect(quotaBlockedText({ used: 3, limit: 4, next_release_at: null, next_available_at: null })).toBeUndefined();
	});
});
