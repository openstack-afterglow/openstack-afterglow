import { readonly, writable } from 'svelte/store';

const pending = writable(false);
let count = 0;
export const secondFactorResultPending = readonly(pending);

/** Keep the tab alive until a one-time result has been acknowledged. No secrets live here. */
export function holdSecondFactorResult() {
	pending.set(++count > 0);
	let released = false;
	return () => { if (!released) { released = true; pending.set(--count > 0); } };
}
