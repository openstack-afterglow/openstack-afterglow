import { get, writable } from 'svelte/store';

// Every authenticated request pays a full native authority check, and a burst of them slows
// each one. Badges, the avatar and tour status therefore wait while the page's own project
// authority read is in flight, bounded so a stuck read never hides them.
const MAX_WAIT_MS = 4000;

/** Set by the project permission store while its authority read is in flight. */
export const authorityReadInFlight = writable(false);

/** A promise to await before a chrome read, or null when nothing is in flight (stays synchronous). */
export function criticalBootPending(): Promise<void> | null {
	if (!get(authorityReadInFlight)) return null;
	return new Promise((resolve) => {
		let unsubscribe = () => {};
		const done = () => { clearTimeout(timer); unsubscribe(); resolve(); };
		const timer = setTimeout(done, MAX_WAIT_MS);
		unsubscribe = authorityReadInFlight.subscribe((busy) => { if (!busy) queueMicrotask(done); });
	});
}
