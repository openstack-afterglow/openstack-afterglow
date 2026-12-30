import { page } from '$app/state';
import type { ReadableUrl } from '$lib/utils/readableUrl';
import { untrack } from 'svelte';
import { toStore, type Readable } from 'svelte/store';

/**
 * The current page URL as a store, for consumers that subscribe instead of deriving.
 * Call it during component initialization. Subscribers run untracked so that state they
 * read cannot re-run them for the same navigation.
 */
export function pageUrlStore(): Readable<ReadableUrl> {
	const url = toStore(() => page.url);
	return { subscribe: (run) => url.subscribe((value) => untrack(() => run(value))) };
}
