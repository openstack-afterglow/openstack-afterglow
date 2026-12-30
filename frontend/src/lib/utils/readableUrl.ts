/** What URL readers need; both `URL` and SvelteKit's read-only `page.url` satisfy it. */
export type ReadableUrl = Pick<URL, 'href' | 'pathname' | 'search' | 'hash' | 'origin'> & {
	searchParams: Pick<URLSearchParams, 'get' | 'getAll' | 'has' | 'toString'>;
};
