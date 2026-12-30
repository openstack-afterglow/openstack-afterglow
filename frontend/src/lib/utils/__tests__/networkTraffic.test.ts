import { afterEach, describe, expect, it } from 'vitest';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { EMPTY_FILTERS, formatBytes, formatShare, serviceLabel, trafficQuery } from '../networkTraffic';

afterEach(() => initLocale('ko'));

describe('instance traffic text', () => {
	it('asks only for the filters that are set', () => {
		expect(trafficQuery('24h', EMPTY_FILTERS)).toBe('range=24h');
		expect(trafficQuery('1h', { ...EMPTY_FILTERS, peer: '2001:db8::1', port: '443' })).toBe('range=1h&port=443&peer=2001%3Adb8%3A%3A1');
	});
	it('writes sizes, shares and services', () => {
		initLocale('en');
		expect([0, 999, 1500, 2_340_000, 5e15].map(formatBytes)).toEqual(['0 B', '999 B', '1.5 KB', '2.3 MB', '5 PB']);
		expect(formatShare(1, 0)).toBe('0%');
		const service = { service: '', protocol: 'tcp', protocol_number: 6, port: 8080, name: 'HTTP (8080)', side: 'peer' } as const;
		expect(serviceLabel(service)).toBe('HTTP · 8080/TCP');
		expect(serviceLabel({ ...service, port: 9999, name: null })).toBe('9999/TCP');
		expect(serviceLabel({ ...service, protocol: 'other', protocol_number: 47, port: null, name: null })).toBe('IP 47');
	});
});
