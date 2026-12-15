import type { AssetGlyphVariant } from '$lib/components/ui/AssetGlyph.svelte';

/** Message family for an error page. Statuses without their own family fall back to `client` or `server`. */
export type HttpErrorKind =
	| 'badRequest'
	| 'unauthorized'
	| 'forbidden'
	| 'notFound'
	| 'timeout'
	| 'tooManyRequests'
	| 'client'
	| 'server'
	| 'badGateway'
	| 'unavailable'
	| 'gatewayTimeout';

/** The single most useful next step. `home` pages offer "back" as the secondary action. */
export type HttpErrorRecovery = 'home' | 'login' | 'retry';

export interface HttpErrorPresentation {
	kind: HttpErrorKind;
	glyph: AssetGlyphVariant;
	recovery: HttpErrorRecovery;
}

const BY_STATUS: Record<number, HttpErrorKind> = {
	400: 'badRequest',
	401: 'unauthorized',
	403: 'forbidden',
	404: 'notFound',
	410: 'notFound',
	408: 'timeout',
	429: 'tooManyRequests',
	502: 'badGateway',
	503: 'unavailable',
	504: 'gatewayTimeout',
};

const GLYPH: Record<HttpErrorKind, AssetGlyphVariant> = {
	badRequest: 'error',
	unauthorized: 'locked',
	forbidden: 'locked',
	notFound: 'search',
	timeout: 'connecting',
	tooManyRequests: 'queued',
	client: 'error',
	server: 'error',
	badGateway: 'offline',
	unavailable: 'offline',
	gatewayTimeout: 'connecting',
};

const RECOVERY: Record<HttpErrorKind, HttpErrorRecovery> = {
	badRequest: 'home',
	unauthorized: 'login',
	forbidden: 'home',
	notFound: 'home',
	timeout: 'retry',
	tooManyRequests: 'retry',
	client: 'home',
	server: 'retry',
	badGateway: 'retry',
	unavailable: 'retry',
	gatewayTimeout: 'retry',
};

export function httpErrorKind(status: number): HttpErrorKind {
	const known = BY_STATUS[status];
	if (known) return known;
	// An error page always describes a failure: anything that is not a 4xx is treated as a server fault.
	return status >= 400 && status < 500 ? 'client' : 'server';
}

export function httpErrorPresentation(status: number): HttpErrorPresentation {
	const kind = httpErrorKind(status);
	return { kind, glyph: GLYPH[kind], recovery: RECOVERY[kind] };
}

/** Where "home" leads: the console the visitor was in, or the public entry page. */
export function httpErrorHomeHref(pathname: string, loggedIn: boolean): string {
	if (!loggedIn) return '/';
	return pathname === '/admin' || pathname.startsWith('/admin/') ? '/admin' : '/dashboard';
}
