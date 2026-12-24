import { describe, expect, it } from 'vitest';
import {
	decodeLimitRefusal, formatLimitTime, limitLabel, limitPercent, limitRefusal, limitRefusalMessage, limitRemaining,
	parseUsageRates, providerObservationStale, ratesPath, refusalResetTime, type UsageLimit
} from '../chatLimits';
import { t } from '$lib/i18n/ns/chat-limits';

const reset = '2027-01-01T00:00:00Z';
const entry: UsageLimit = { kind: 'user_monthly', api_key_id: null, label: null, used: 90, reserved: 20, limit: 100, unit: 'credits', resets_at: reset, blocked: true };

describe('Lumen limits', () => {
	it('builds the fixed contract query', () => {
		expect(ratesPath('day')).toBe('/api/v1/chat/usage/rates?window=day');
		expect(ratesPath('month', 'domain', { apiKeyId: '7', model: 'a/b c' })).toBe('/api/v1/chat/usage/rates?window=month&api_key_id=7&model=a%2Fb+c&scope=domain');
	});

	it('counts reserved credits and never reports a negative remainder', () => {
		expect(limitPercent(entry)).toBeCloseTo(110);
		expect(limitRemaining(entry)).toBe(0);
		expect([limitPercent({ ...entry, limit: null }), limitRemaining({ ...entry, limit: null })]).toEqual([null, null]);
	});

	it('treats an unreadable or old provider observation as stale', () => {
		const now = Date.parse('2026-12-25T03:00:00Z');
		expect(providerObservationStale('2026-12-25T02:55:00Z', now)).toBe(false);
		expect(providerObservationStale('2026-12-25T02:54:59Z', now)).toBe(true);
		expect(providerObservationStale('unknown', now)).toBe(true);
	});

	it('rejects a body that is not the contract', () => {
		for (const body of [null, {}, [], { current: {}, series: [] }]) expect(() => parseUsageRates(body)).toThrow();
	});

	it.each([
		[{ detail: 'user_monthly_limit' }],
		[{ detail: { code: 'user_monthly_limit', message: 'private' } }],
		[{ error: { code: 'user_monthly_limit', message: 'private' } }],
		[{ code: 'user_monthly_limit' }]
	])('decodes only the refusal code: %j', (body) => {
		expect(decodeLimitRefusal(body, new Headers())).toEqual({ code: 'user_monthly_limit' });
	});

	it('uses the source header for a provider limit and only a numeric Retry-After', () => {
		const headers = (retry: string) => new Headers({ 'X-Lumen-Limit-Source': 'provider', 'Retry-After': retry });
		expect(decodeLimitRefusal({ detail: 'busy' }, headers('30'))).toEqual({ code: 'provider_rate_limited', retryAfterSeconds: 30 });
		expect(decodeLimitRefusal(null, headers('Wed, 21 Oct 2026 07:28:00 GMT'))).toEqual({ code: 'provider_rate_limited' });
		expect(decodeLimitRefusal({ detail: 'busy' }, new Headers({ 'Retry-After': '30' }))).toBeUndefined();
	});

	it('names the limit, its reset time or the provider', () => {
		expect(limitRefusalMessage({ code: 'api_key_weekly_limit', resetsAt: reset })).toBe(
			`${t('chat.refused', { limit: limitLabel('api_key_weekly') })} ${t('chat.resets', { time: formatLimitTime(reset) })}`);
		expect(limitRefusalMessage({ code: 'provider_rate_limited', retryAfterSeconds: 30 })).toBe(`${t('chat.provider')} ${t('chat.retryAfter', { seconds: 30 })}`);
		expect(limitRefusalMessage({ code: 'provider_rate_limited' })).toContain(t('chat.retryLater'));
		expect(limitRefusal('user_weekly_limit')).toEqual({ code: 'user_weekly_limit' });
		expect(limitRefusal(new Error('Model quota exceeded'))).toBeUndefined();
	});

	it('finds the reset time of the same kind even when only the hold did not fit', () => {
		expect(refusalResetTime('user_monthly_limit', [entry])).toBe(reset);
		expect(refusalResetTime('user_monthly_limit', [{ ...entry, blocked: false }])).toBe(reset);
		expect(refusalResetTime('user_monthly_limit', [{ ...entry, resets_at: null }])).toBeUndefined();
		expect(refusalResetTime('user_weekly_limit', [entry])).toBeUndefined();
	});
});
