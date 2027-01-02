import { afterEach, describe, expect, it } from 'vitest';
import { get } from 'svelte/store';
import { initSiteConfig } from '$lib/config/site';
import { auth, authReady, enterMockAuth, exitMockAuth, projectSwitching, setLoginAuth } from '$lib/stores/auth';
import { buildMockAuth } from '$lib/mockup/auth';
import { canOfferTour, canStartTour, isRealAdminSession, practiceRefusal, realRefusal } from '../access';

function signInReal(isSystemAdmin: boolean): void {
	exitMockAuth();
	setLoginAuth({ token: 'real-token', userId: 'u1', username: 'real', isSystemAdmin });
	authReady.set(true);
}

afterEach(() => {
	exitMockAuth();
	authReady.set(false);
	projectSwitching.set(false);
});

describe('real administrator tour gate', () => {
	it('refuses the synthetic tutorial admin even though it carries isSystemAdmin', () => {
		enterMockAuth(buildMockAuth('admin', '/admin/system-admins'), 'admin');
		expect(get(auth).isSystemAdmin).toBe(true);
		expect(isRealAdminSession()).toBe(false);
		expect(canStartTour('admin-system-admins')).toBe(false);
		expect(canStartTour('admin-user-credentials')).toBe(false);
		expect(canStartTour('admin-settings')).toBe(false);
	});

	it('opens for a verified real system administrator', () => {
		signInReal(true);
		expect(canStartTour('admin-system-admins')).toBe(true);
	});

	it('refuses a real non-administrator, an unverified session and a project switch', () => {
		signInReal(false);
		expect(canStartTour('admin-settings')).toBe(false);
		signInReal(true);
		authReady.set(false);
		expect(canStartTour('admin-settings')).toBe(false);
		authReady.set(true);
		projectSwitching.set(true);
		expect(canStartTour('admin-settings')).toBe(false);
	});

	it('never restricts ordinary tours, including in the tutorial profile', () => {
		enterMockAuth(buildMockAuth('admin', '/admin/projects'), 'admin');
		expect(canStartTour('admin-projects')).toBe(true);
		expect(canStartTour('vm-create')).toBe(true);
	});

	it('runs user tours on the real resources of any signed-in person', () => {
		signInReal(false);
		expect(canStartTour('vm-create')).toBe(true);
		expect(canStartTour('gpu-reservation')).toBe(true);
		expect(realRefusal('admin-compute')).toBe('admin');
		expect(realRefusal('gpu-resident-create')).toBe('manager');
		auth.update((state) => ({ ...state, isDomainManager: true }));
		expect(realRefusal('gpu-resident-create')).toBeNull();
	});

	it('keeps platform tours practice-only, for administrators too', () => {
		signInReal(true);
		for (const [tour, why] of [['admin-projects', 'platform'], ['admin-networks', 'shared'], ['admin-announcements', 'announce']] as const) {
			expect(realRefusal(tour)).toBe(why);
			expect(practiceRefusal(tour)).toBeNull();
			expect(canStartTour(tour)).toBe(false);
			expect(canOfferTour(tour)).toBe(true);
		}
		expect(canStartTour('admin-compute')).toBe(true);
		expect(practiceRefusal('admin-settings')).toBe('noExample');
	});
});

describe('personal and account spaces', () => {
	const orgTours = ['gpu-reservation', 'gpu-resident-create', 'iam-projects'] as const;
	const inSpace = (kind: 'personal' | 'account' | 'organization', isSystemAdmin: boolean) => {
		exitMockAuth();
		setLoginAuth({ token: 'real-token', userId: 'u1', username: 'real', isSystemAdmin, isDomainManager: true, domainId: 'd1', availableDomains: [{ id: 'd1', name: 'd', kind }] });
		authReady.set(true);
	};

	it.each(['personal', 'account'] as const)('offers no guide of an organization feature in a %s space', (kind) => {
		inSpace(kind, true);
		for (const tour of [...orgTours, 'gpu-volume'] as const) {
			expect(canOfferTour(tour)).toBe(false);
			expect(canStartTour(tour)).toBe(false);
		}
		for (const tour of orgTours) expect(realRefusal(tour)).toBe('space');
		expect(canStartTour('volume')).toBe(true);
		expect(canStartTour('vm-create')).toBe(true);
	});

	it('keeps them in an organization space', () => {
		inSpace('organization', false);
		for (const tour of orgTours) expect(canOfferTour(tour)).toBe(true);
	});
});

describe('instance traffic', () => {
	afterEach(() => initSiteConfig({ services: { network_traffic: false } }));

	it('is offered only where the feature is on, or with example data', () => {
		signInReal(false);
		expect(canOfferTour('instance-traffic')).toBe(false);
		initSiteConfig({ services: { network_traffic: true } });
		expect(canOfferTour('instance-traffic')).toBe(true);
		initSiteConfig({ services: { network_traffic: false } });
		enterMockAuth(buildMockAuth('on', '/dashboard'), 'on');
		expect(canOfferTour('instance-traffic')).toBe(true);
	});
});
