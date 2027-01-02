import { derived, get, type Readable } from 'svelte/store';
import { siteConfig } from '$lib/config/site';
import * as authStores from '$lib/stores/auth';
import { isSeparatedSpace } from '$lib/stores/separatedSpace';
import { TOUR_POLICY, type PracticeOnlyReason } from './policy';
import { isTourId, type TourId } from './tours';

/** Example data is active in this tab: nothing can reach a real resource. */
export function isPracticeSession(): boolean {
	return Object.hasOwn(authStores, 'isMockAuthActive') ? authStores.isMockAuthActive() : true;
}

/** A live, verified session of a person, never the tutorial profile. */
function isRealSession(): boolean {
	if (isPracticeSession()) return false;
	if (
		!Object.hasOwn(authStores, 'auth')
		|| !Object.hasOwn(authStores, 'authReady')
		|| !Object.hasOwn(authStores, 'projectSwitching')
		|| !Object.hasOwn(authStores, 'logoutInProgress')
	) return false;
	return get(authStores.auth).token !== null
		&& get(authStores.authReady)
		&& !get(authStores.projectSwitching)
		&& !get(authStores.logoutInProgress);
}

/** A live, verified system administrator session (never the tutorial profile, whose admin carries the same flag). */
export function isRealAdminSession(): boolean {
	return isRealSession() && get(authStores.auth).isSystemAdmin === true;
}

/** Why a mode cannot be chosen. Texts: `choice.why.*`. */
export type ModeRefusal = PracticeOnlyReason | 'space' | 'admin' | 'manager' | 'signIn' | 'noExample';

/** Tours of features the server refuses in a Personal or account space (`services/space_policy.py`). */
const ORGANIZATION_TOURS: ReadonlySet<TourId> = new Set<TourId>(['gpu-reservation', 'gpu-resident-create', 'gpu-volume', 'iam-projects']);

function refusedBySpace(tourId: TourId): boolean {
	return ORGANIZATION_TOURS.has(tourId) && isRealSession() && isSeparatedSpace(get(authStores.auth));
}

/** `null` when the tour can run with the real resources of this session. */
export function realRefusal(tourId: TourId): ModeRefusal | null {
	const policy = TOUR_POLICY[tourId];
	if (policy.real === null) return policy.why ?? 'platform';
	// The tab with example data knows nothing about the real account; the real page decides after the change.
	if (isPracticeSession()) return Object.hasOwn(authStores, 'hasSessionMarker') && authStores.hasSessionMarker() ? null : 'signIn';
	if (!isRealSession()) return 'signIn';
	if (refusedBySpace(tourId)) return 'space';
	const state = get(authStores.auth);
	if (policy.real === 'admin' && !state.isSystemAdmin) return 'admin';
	if (policy.real === 'manager' && !state.isSystemAdmin && !state.isDomainManager) return 'manager';
	return null;
}

export function practiceRefusal(tourId: TourId): ModeRefusal | null {
	return TOUR_POLICY[tourId].practice === null ? 'noExample' : null;
}

/** Single start gate for the guide itself: example data runs practice, a real session runs real tours. */
export function canStartTour(tourId: string): boolean {
	if (!isTourId(tourId)) return false;
	if (!isPracticeSession()) return realRefusal(tourId) === null;
	const policy = TOUR_POLICY[tourId];
	if (policy.practice === null) return false;
	return !(tourId === 'gpu-resident-create' && Object.hasOwn(authStores, 'auth') && !get(authStores.auth).isSystemAdmin);
}

/** Whether a start button makes sense here: the tour runs now, or example data can be opened from this session. */
export function canOfferTour(tourId: string): boolean {
	if (!isTourId(tourId)) return false;
	// The feature itself is not there in this space, so its guide is not advertised either.
	if (refusedBySpace(tourId)) return false;
	if (tourId === 'instance-traffic' && !isPracticeSession() && !get(siteConfig).services?.network_traffic) return false;
	if (canStartTour(tourId)) return true;
	if (isPracticeSession() || !isRealSession() || TOUR_POLICY[tourId].practice === null) return false;
	// Administrator pages exist for administrators only; their tours are not advertised to others.
	return !tourId.startsWith('admin-') || get(authStores.auth).isSystemAdmin === true;
}

/** Reactive presentation gate shared by launchers and route-level layout wrappers. */
export function tourAvailability(tourId: string): Readable<boolean> {
	const stores: Readable<unknown>[] = [siteConfig];
	if (Object.hasOwn(authStores, 'auth')) stores.push(authStores.auth as Readable<unknown>);
	if (Object.hasOwn(authStores, 'authReady')) stores.push(authStores.authReady as Readable<unknown>);
	if (Object.hasOwn(authStores, 'projectSwitching')) stores.push(authStores.projectSwitching as Readable<unknown>);
	if (Object.hasOwn(authStores, 'logoutInProgress')) stores.push(authStores.logoutInProgress as Readable<unknown>);
	return derived(stores, () => canOfferTour(tourId));
}
