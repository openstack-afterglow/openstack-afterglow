import { writable } from 'svelte/store';
import type { TourId } from './tours';
import { getTour, TOUR_QUERY_KEY } from './tours';
import { MOCKUP_QUERY_KEY } from '$lib/mockup/contracts';
import { TOUR_POLICY } from './policy';
import type { TourMode } from './engine';

/** The tour whose mode the person is choosing. */
export const tourChoice = writable<TourId | null>(null);

const CHOICE_KEY = 'afterglow_tour_mode';

export function lastMode(): TourMode {
	try { return localStorage.getItem(CHOICE_KEY) === 'practice' ? 'practice' : 'real'; } catch { return 'real'; }
}

export function rememberMode(mode: TourMode): void {
	try { localStorage.setItem(CHOICE_KEY, mode); } catch { /* the choice is asked again */ }
}

export function chooseTourMode(tour: TourId): void {
	tourChoice.set(tour);
}

function startUrl(tour: TourId, mockup: string): string {
	const route = getTour(tour)?.steps[0].route ?? '/dashboard';
	const [path, query = ''] = route.split('?');
	const params = new URLSearchParams(query);
	params.set(MOCKUP_QUERY_KEY, mockup);
	params.set(TOUR_QUERY_KEY, tour);
	return `${path}?${params}`;
}

/** Example data for this tour. It opens in its own tab, so the signed-in page and its input stay as they are. */
export function practiceHref(tour: TourId): string | null {
	const profile = TOUR_POLICY[tour].practice;
	return profile === null ? null : startUrl(tour, profile);
}

/** Leaves the example data of this tab; the real page then asks once more before anything real starts. */
export function realHref(tour: TourId): string {
	return startUrl(tour, 'off');
}
