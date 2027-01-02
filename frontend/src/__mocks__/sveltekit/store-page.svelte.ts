import { flushSync } from 'svelte';

/** The part of a store contract these mocks rely on; hand-rolled test stores qualify. */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type PageSource = { subscribe: (run: (value: any) => void) => unknown };

const KEYS = ['data', 'error', 'form', 'params', 'route', 'state', 'status', 'url'] as const;

/**
 * Adapts a test's page store to the `$app/state` mock: tests keep driving it with `set`/`update`,
 * components read `page.url` and friends reactively.
 */
export async function storePage<S extends PageSource>(factory: () => { page: S } | Promise<{ page: S }>) {
	const source = (await factory()).page;
	let current: Record<string, unknown> = {};
	let writes = 0;
	let version = $state(0);
	source.subscribe((value: unknown) => {
		current = value as Record<string, unknown>;
		version = ++writes;
		// SvelteKit changes `page` only through navigations, which are asynchronous, so effects see
		// every URL. Flush each write; otherwise two writes in one test turn would collapse into one.
		flushSync();
	});
	const page = { ...source };
	for (const key of KEYS) {
		Object.defineProperty(page, key, { enumerable: true, get: () => (void version, current[key]) });
	}
	return { page };
}
