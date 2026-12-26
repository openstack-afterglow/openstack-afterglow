import { get, writable } from 'svelte/store';

// Every authenticated request pays a full native authority check, and a burst of them slows
// each one. Chrome reads (badges, avatar, tour status, project picker and capability, interaction
// telemetry) therefore wait while the page's own project authority read is in flight, bounded so
// a stuck read never hides them.
const MAX_WAIT_MS = 4000;

/** Set by the project permission store while its authority read is in flight. */
export const authorityReadInFlight = writable(false);

// A page load opens the gate before the session check (/auth/me) starts, so chrome reads issued
// between that check and the permission read cannot slip ahead. The first settled permission
// read, or the bound, closes it. Without beginBootGate (tests, embedded surfaces) it stays closed.
const bootGateOpen = writable(false);
let bootGateTimer: ReturnType<typeof setTimeout> | undefined;

/** Called once by the root layout when a browser page boots. */
export function beginBootGate(): void {
	clearTimeout(bootGateTimer);
	bootGateOpen.set(true);
	bootGateTimer = setTimeout(settleBootGate, MAX_WAIT_MS);
}

/** The first permission read for a real scope has settled (success or failure), or no scope exists. */
export function settleBootGate(): void {
	clearTimeout(bootGateTimer);
	bootGateTimer = undefined;
	bootGateOpen.set(false);
}

function pending(): boolean {
	return get(bootGateOpen) || get(authorityReadInFlight);
}

/** Synchronous check for periodic work that simply skips a tick while boot is pending. */
export function criticalBootActive(): boolean {
	return pending();
}

/** A promise to await before a chrome read, or null when nothing is in flight (stays synchronous). */
export function criticalBootPending(): Promise<void> | null {
	if (!pending()) return null;
	const { promise, resolve } = Promise.withResolvers<void>();
	const unsubscribers: (() => void)[] = [];
	let finished = false;
	const done = () => {
		if (finished) return;
		finished = true;
		clearTimeout(timer);
		for (const unsubscribe of unsubscribers) unsubscribe();
		resolve();
	};
	const timer = setTimeout(done, MAX_WAIT_MS);
	const check = () => { if (!pending()) queueMicrotask(done); };
	unsubscribers.push(authorityReadInFlight.subscribe(check), bootGateOpen.subscribe(check));
	return promise;
}
