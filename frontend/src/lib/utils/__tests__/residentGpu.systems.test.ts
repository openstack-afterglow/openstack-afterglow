import { describe, expect, it } from 'vitest';
import { initLocale, setLocale } from '$lib/i18n/runtime.svelte';
import { allNavItems } from '$lib/config/nav';
import { DEFAULT_BETA_FEATURES } from '$lib/stores/betaFeatures';
import { gpuLabel } from '../residentGpu';
import { carriedChoice, reservationHref, systemSize, withoutChoice } from '../highPerformance';

describe('systems without a GPU', () => {
	it('are named by their size', () => {
		expect(gpuLabel({ gpu_profile: '16 vCPU / 64 GiB', gpu_count: 0 })).toBe('16 vCPU / 64 GiB');
		expect(gpuLabel({ gpu_profile: 'H100', gpu_count: 2 })).toBe('H100 ×2');
		expect(systemSize(12, 32769)).toBe('12 vCPU / 32 GiB');
		expect(systemSize(12, 34304)).toBe('12 vCPU / 33.5 GiB');
	});

	it('carry the choice in the address and leave the rest of it alone', () => {
		const href = reservationHref({ flavor: 'a b', image: 'i', network: null, name: '' });
		expect(href).toBe('/dashboard/compute/gpu-reservations?flavor=a+b&image=i');
		expect(carriedChoice(new URL(href, 'http://x').searchParams)).toEqual({ flavor: 'a b', image: 'i', network: '', name: '' });
		expect(carriedChoice(new URLSearchParams('tab=manage'))).toBeNull();
		expect(String(withoutChoice('http://x/p?flavor=a&image=i&tab=manage'))).toBe('http://x/p?tab=manage');
	});

	it.each([['ko', '고성능 컴퓨팅 예약', 'GPU 예약'], ['en', 'High-performance computing reservations', 'GPU reservations']])('is found by its former name in %s', async (locale, name, former) => {
		initLocale(locale as 'ko');
		await setLocale(locale as 'ko');
		const item = allNavItems(false, DEFAULT_BETA_FEATURES).find((entry) => entry.href === '/dashboard/compute/gpu-reservations')!;
		expect(item.label).toBe(name);
		expect(item.searchTerms).toContain(former);
		await setLocale('ko');
	});
});
