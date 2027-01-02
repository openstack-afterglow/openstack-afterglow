// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Handle } from '@sveltejs/kit/hooks';

import type { PublicSiteConfig } from '$lib/types/siteConfig';
import { LOCALES, LOCALE_COOKIE } from '$lib/i18n/locales';

const baseConfig: PublicSiteConfig = {
	site_name: 'Afterglow',
	site_description: 'OpenStack VM + OverlayFS 배포 플랫폼',
	logo_path: '/afterglow-logo.svg',
	logo_dark_path: '/afterglow-logo.svg',
	logo_light_path: '/afterglow-logo.svg',
	favicon_path: '/favicon.svg',
	refresh_interval_ms: 5000,
	services: {
		magnum: false,
		manila: false,
		k3s: false,
		trove: false,
		swift: false,
		barbican: false,
		waygate: false,
		chat: false,
		mcp: false,
	},
	runtime: {
		api_base: 'https://api.example.com',
		s3_base: '',
		grafana_base: 'https://grafana.example.com',
		grafana_sign_in_base: 'https://gitlab.example.com',
		librechat_base: '',
	},
};

type CookieJar = Record<string, string | undefined>;

interface LanguageRequest {
	event: Parameters<Handle>[0]['event'];
}

function createRequest(url: string, initialCookies: CookieJar = {}, routeId: string | null = '/[...path]') {
	const jar = { ...initialCookies };
	const cookies = {
		get: vi.fn((name: string) => jar[name]),
		set: vi.fn((name: string, value: string) => {
			jar[name] = value;
		}),
		delete: vi.fn((name: string) => {
			delete jar[name];
		}),
	};
	const event = {
		url: new URL(url),
		request: new Request(url),
		getClientAddress: vi.fn(() => '192.0.2.10'),
		locals: {},
		cookies,
		route: { id: routeId },
	} as unknown as Parameters<Handle>[0]['event'];
	const resolve = vi.fn(async () => new Response('ok', { status: 200, headers: new Headers() }));
	return { cookies, event, resolve, jar };
}

async function loadHandle(reporting = false) {
	vi.resetModules();
	vi.stubEnv('TRAFFIC_ANALYTICS_INGEST_URL', reporting ? 'http://backend:8000/api/v1/monitoring/traffic/events' : '');
	vi.stubEnv('TRAFFIC_ANALYTICS_INGEST_KEY', reporting ? 'k'.repeat(32) : '');
	vi.stubEnv('TRAFFIC_ANALYTICS_PEER_IS_SOCKET', 'false');
	vi.doMock('$lib/server/config', () => ({
		loadPublicSiteConfig: () => baseConfig,
	}));
	// Dynamic import required: hooks.server reads the mocked config module during module evaluation.
	return import('./hooks.server');
}

afterEach(() => {
	vi.resetModules();
	vi.doUnmock('$lib/server/config');
	vi.doUnmock('$app/env');
	vi.unstubAllEnvs();
	vi.unstubAllGlobals();
});

describe('frontend health', () => {
	it('returns health JSON without a browser session', async () => {
		const { handle } = await loadHandle();
		const { GET } = await import('./routes/health/+server');
		const { event } = createRequest('http://frontend.example.com/health', {}, '/health');

		const response = await handle({ event, resolve: async () => GET() });

		expect(response.status).toBe(200);
		expect(await response.json()).toEqual({ status: 'ok' });
	});

	it('allows the API WebSocket origin used by terminal transports', async () => {
		const { handle } = await loadHandle();
		const request = createRequest('http://frontend.example.com/login');

		const response = await handle({ event: request.event, resolve: request.resolve });

		expect(response.headers.get('Content-Security-Policy')).toContain(
			"connect-src 'self' https://api.example.com wss://api.example.com",
		);
	});

	it.each(['/login', '/dashboard/chat/realtime', '/dashboard/chat/audio'])('allows only same-origin microphone access for SPA navigation from %s', async (path) => {
		const { handle } = await loadHandle();
		const request = createRequest(`https://frontend.example.com${path}`, { afterglow_session: '1' });
		const response = await handle({ event: request.event, resolve: request.resolve });
		expect(response.headers.get('Permissions-Policy')).toBe('camera=(), microphone=(self), geolocation=()');
		expect(response.headers.get('X-Frame-Options')).toBe('DENY');
	});

	it('lets audio players load browser-created object URLs without remote media origins', async () => {
		const { handle } = await loadHandle();
		const request = createRequest('http://frontend.example.com/login');

		const response = await handle({ event: request.event, resolve: request.resolve });

		const directives = (response.headers.get('Content-Security-Policy') ?? '').split(';').map((part) => part.trim());
		expect(directives).toContain("media-src 'self' blob:");
	});

	it('lets bundled KaTeX fonts load from data URIs without opening other font origins', async () => {
		const { handle } = await loadHandle();
		const request = createRequest('http://frontend.example.com/login');

		const response = await handle({ event: request.event, resolve: request.resolve });

		const directives = (response.headers.get('Content-Security-Policy') ?? '').split(';').map((part) => part.trim());
		expect(directives).toContain("font-src 'self' data: https://fonts.gstatic.com");
	});

	it('allows only the fixed Gravatar image origin without expanding API connection authority', async () => {
		const { handle } = await loadHandle();
		const request = createRequest('http://frontend.example.com/login');
		const response = await handle({ event: request.event, resolve: request.resolve });
		const directives = (response.headers.get('Content-Security-Policy') ?? '').split(';').map(part => part.trim());
		const images = directives.find(part => part.startsWith('img-src '))!;
		expect(images.split(' ')).toContain('https://www.gravatar.com');
		expect(images).not.toContain('https: ');
		expect(directives.find(part => part.startsWith('connect-src '))).not.toContain('gravatar');
	});
});

describe('authenticated project-independent account and domain surfaces', () => {
	it.each(['/select-domain', '/dashboard/iam', '/dashboard/iam/users', '/dashboard/iam/projects', '/dashboard/iam/groups', '/dashboard/account', '/dashboard/account/mcp', '/dashboard/account/keypairs', '/dashboard/account/api-access'])('keeps %s authenticated without requiring a project cookie', async (path) => {
		const { handle } = await loadHandle();
		const anonymous = createRequest(`http://frontend.example.com${path}`, {}, path);
		const denied = await handle({ event: anonymous.event, resolve: anonymous.resolve });
		expect(denied.status).toBe(302);
		expect(denied.headers.get('Location')).toBe('/login');
		expect(anonymous.resolve).not.toHaveBeenCalled();
		const signedIn = createRequest(`http://frontend.example.com${path}`, { afterglow_session: '1' }, path);
		const allowed = await handle({ event: signedIn.event, resolve: signedIn.resolve });
		expect(allowed.status).toBe(200);
		expect(allowed.headers.get('Location')).toBeNull();
		expect(signedIn.resolve).toHaveBeenCalledOnce();
	});
	it('serves only the console-log bootstrap shell without the SSR session marker', async () => {
		const { handle } = await loadHandle();
		const popup = createRequest('http://frontend.example.com/dashboard/compute/instances/vm-1/console-log');
		const response = await handle({ event: popup.event, resolve: popup.resolve });
		expect(response.status).toBe(200);
		expect(popup.resolve).toHaveBeenCalledOnce();

		const detail = createRequest('http://frontend.example.com/dashboard/compute/instances/vm-1');
		const denied = await handle({ event: detail.event, resolve: detail.resolve });
		expect(denied.status).toBe(302);
		expect(denied.headers.get('Location')).toBe('/login');
		expect(detail.resolve).not.toHaveBeenCalled();
	});

});


describe('public install scripts', () => {
	it.each(['/install-gpu-monitoring.sh', '/install/lumen.sh', '/install/lumen.ps1'])(
		'serves %s without a session', async (path) => {
			const { handle } = await loadHandle();
			const request = createRequest(`https://frontend.example.com${path}`);
			await handle({ event: request.event, resolve: request.resolve });
			expect(request.resolve).toHaveBeenCalled();
		},
	);

	it.each([
		'/other.sh',
		'/install/other.sh',
		'/install/other.ps1',
		'/install-gpu-monitoring.sh/extra',
		'/install-gpu-monitoring.shx',
	])('requires authentication for unmatched script path %s', async (path) => {
		const { handle } = await loadHandle();
		const request = createRequest(`https://frontend.example.com${path}`);
		const response = await handle({ event: request.event, resolve: request.resolve });
		expect(response.status).toBe(302);
		expect(response.headers.get('Location')).toBe('/login');
		expect(request.resolve).not.toHaveBeenCalled();
	});
});

describe('public service documentation', () => {
	it.each(['/docs', '/docs/nova', '/docs/lumen?tutorial=on', '/docs/waygate?tutorial=admin'])(
		'serves %s without a session or tutorial redirect', async (path) => {
			const { handle } = await loadHandle();
			const request = createRequest(`http://frontend.example.com${path}`);
			const response = await handle({ event: request.event, resolve: request.resolve });
			expect(response.status).toBe(200);
			expect(response.headers.get('Location')).toBeNull();
			expect(response.headers.get('X-Content-Type-Options')).toBe('nosniff');
		},
	);

	it.each(['/docsevil', '/docs-admin'])('does not exempt near-prefix %s from authentication', async (path) => {
		const { handle } = await loadHandle();
		const request = createRequest(`http://frontend.example.com${path}`);
		const response = await handle({ event: request.event, resolve: request.resolve });
		expect(response.status).toBe(302);
		expect(response.headers.get('Location')).toBe('/login');
	});

	it.each([false, true])('preserves missing-document 404 with a session=%s', async (signedIn) => {
		const { handle } = await loadHandle();
		const { event } = createNavRequest('http://frontend.example.com/docs/unknown', {
			cookies: signedIn ? { afterglow_session: '1' } : {},
		});
		const response = await handle({ event, resolve: async () => new Response('missing document', { status: 404 }) });
		expect(response.status).toBe(404);
	});
});

describe('shared browser language preference', () => {
	async function renderLanguage(handle: Handle, request: LanguageRequest) {
		return handle({ event: request.event, resolve: async (_event, options) => {
			const html = await options!.transformPageChunk!({ html: '<html lang="%afterglow.lang%"></html>', done: true });
			return new Response(html);
		} });
	}

	it.each(LOCALES)('renders docs, login and authenticated pages in the saved %s language', async (locale) => {
		const { handle } = await loadHandle();
		for (const path of ['/', '/docs', '/docs/nova', '/login', '/dashboard']) {
			const request = createRequest(`https://frontend.example.com${path}`, {
				[LOCALE_COOKIE]: locale, afterglow_session: '1',
			});
			const response = await renderLanguage(handle, request);
			expect(await response.text()).toBe(`<html lang="${locale}"></html>`);
			expect(request.event.locals.locale).toBe(locale);
		}
	});

	it.each(LOCALES)('persists an explicit docs choice of %s for subsequent login and console requests', async (locale) => {
		const { handle } = await loadHandle();
		const docs = createRequest(`https://frontend.example.com/docs/nova?lang=${locale}`, { afterglow_locale: 'en' });
		expect(await (await renderLanguage(handle, docs)).text()).toBe(`<html lang="${locale}"></html>`);
		expect(docs.cookies.set).toHaveBeenCalledWith('afterglow_locale', locale, {
			path: '/', maxAge: 31536000, sameSite: 'lax', httpOnly: false, secure: true,
		});
		for (const path of ['/login', '/dashboard']) {
			const next = createRequest(`https://frontend.example.com${path}`, { ...docs.jar, afterglow_session: '1' });
			expect(await (await renderLanguage(handle, next)).text()).toBe(`<html lang="${locale}"></html>`);
		}
	});

	it.each([['ja', 'en'], ['nb', 'ms']] as const)('preloads docs language %s without changing saved %s choice', async (selected, saved) => {
		const { handle } = await loadHandle();
		const preload = createRequest(`https://frontend.example.com/docs/nova?lang=${selected}`, { [LOCALE_COOKIE]: saved });
		(preload.event as { isDataRequest: boolean }).isDataRequest = true;
		expect(await (await renderLanguage(handle, preload)).text()).toBe(`<html lang="${selected}"></html>`);
		expect(preload.cookies.set).not.toHaveBeenCalled();
		expect(preload.jar[LOCALE_COOKIE]).toBe(saved);
		const login = createRequest('https://frontend.example.com/login', preload.jar);
		expect(await (await renderLanguage(handle, login)).text()).toBe(`<html lang="${saved}"></html>`);
	});

	it.each([['en-US', 'ja'], ['untrusted', 'sw']] as const)('ignores unsupported docs language %s instead of discarding saved %s', async (unsupported, saved) => {
		const { handle } = await loadHandle();
		const request = createRequest(`https://frontend.example.com/docs?lang=${unsupported}`, { [LOCALE_COOKIE]: saved });
		expect(await (await renderLanguage(handle, request)).text()).toBe(`<html lang="${saved}"></html>`);
		expect(request.cookies.set).not.toHaveBeenCalled();
	});
});

describe('MCP OAuth consent shell', () => {
	it('serves an unauthenticated ticket handoff without caching or referrer leakage', async () => {
		const { handle } = await loadHandle();
		const { load } = await import('./routes/oauth/mcp/authorize/+page.server');
		const request = createRequest('http://frontend.example.com/oauth/mcp/authorize?ticket=' + 'a'.repeat(43));
		const response = await handle({ event: request.event, resolve: async () => {
			const headers = new Headers();
			load({ setHeaders: (values) => Object.entries(values).forEach(([name, value]) => headers.set(name, value)) });
			return new Response('consent shell', { headers });
		} });
		expect(response.status).toBe(200);
		expect(response.headers.get('Location')).toBeNull();
		expect(response.headers.get('Cache-Control')).toBe('no-store');
		expect(response.headers.get('Referrer-Policy')).toBe('no-referrer');
	});

	it('does not make adjacent OAuth routes public', async () => {
		const { handle } = await loadHandle();
		const request = createRequest('http://frontend.example.com/oauth/mcp/authorize-other');
		const response = await handle({ event: request.event, resolve: request.resolve });
		expect(response.status).toBe(302);
		expect(response.headers.get('Location')).toBe('/login');
	});

	it('keeps logout reachable after credentials are removed', async () => {
		const { handle } = await loadHandle();
		const logout = createRequest('http://frontend.example.com/logout');
		const response = await handle({ event: logout.event, resolve: logout.resolve });
		expect(response.status).toBe(200);
		expect(response.headers.get('Location')).toBeNull();
	});

	it.each(['/auth/callback', '/signup', '/recover', '/recover/' + 'r'.repeat(43), '/invitations/' + 'a'.repeat(43), '/registrations/' + 'b'.repeat(43)])(
		'serves the token-bearing sign-in route %s without a session', async (path) => {
			const { handle } = await loadHandle();
			const request = createRequest(`http://frontend.example.com${path}`);
			const response = await handle({ event: request.event, resolve: request.resolve });
			expect(response.status).toBe(200);
			expect(response.headers.get('Location')).toBeNull();
			expect(response.headers.get('Referrer-Policy')).toBe('no-referrer');
		},
	);

	it.each(['/invitations/', '/registrations/', '/recover/', '/signup-other', '/recovery/token', '/auth/gitlab/callback', '/invitationsx/token'])(
		'keeps %s behind authentication', async (path) => {
			const { handle } = await loadHandle();
			const request = createRequest(`http://frontend.example.com${path}`);
			const response = await handle({ event: request.event, resolve: request.resolve });
			expect(response.status).toBe(302);
			expect(response.headers.get('Location')).toBe('/login');
		},
	);
});
describe('hooks.server mockup gating', () => {
	it('redirects logged-out protected routes to /login when mockup mode is off', async () => {
		const { handle } = await loadHandle();
		const request = createRequest('http://frontend.example.com/dashboard');

		const response = await handle({ event: request.event, resolve: request.resolve });

		expect(response.status).toBe(302);
		expect(response.headers.get('Location')).toBe('/login');
		expect(request.resolve).not.toHaveBeenCalled();
	});

	it('bootstraps tutorial mockup from the query without persisting a browser-wide cookie', async () => {
		const { handle } = await loadHandle();
		const request = createRequest('http://frontend.example.com/dashboard?tutorial=on');

		const response = await handle({ event: request.event, resolve: request.resolve });

		expect(response.status).toBe(200);
		expect(request.resolve).toHaveBeenCalledOnce();
		expect(request.cookies.set).not.toHaveBeenCalled();
		expect(request.event.locals).toMatchObject({
			mockup: {
				active: true,
				profile: 'on',
				homePath: '/dashboard',
			},
		});
	});

	it('serves the tutorial volumes page without redirecting', async () => {
		const { handle } = await loadHandle();
		const request = createRequest('http://frontend.example.com/dashboard/volumes?tutorial=on');

		const response = await handle({ event: request.event, resolve: request.resolve });

		expect(response.status).toBe(200);
		expect(request.resolve).toHaveBeenCalledOnce();
	});

	it('redirects unsupported tutorial paths to a query-bearing home route', async () => {
		const { handle } = await loadHandle();
		const request = createRequest('http://frontend.example.com/admin?tutorial=on');

		const response = await handle({ event: request.event, resolve: request.resolve });

		expect(response.status).toBe(302);
		expect(response.headers.get('Location')).toBe('/dashboard?tutorial=on');
		expect(request.resolve).not.toHaveBeenCalled();
		expect(request.cookies.set).not.toHaveBeenCalled();
	});

	it('blocks an admin dynamic route even when its parameter looks like a static asset', async () => {
		const { handle } = await loadHandle();
		const request = createRequest('http://frontend.example.com/dashboard/compute/instances/not-allowed.png?tutorial=admin');

		const response = await handle({ event: request.event, resolve: request.resolve });

		expect(response.status).toBe(302);
		expect(response.headers.get('Location')).toBe('/admin?tutorial=admin');
		expect(request.resolve).not.toHaveBeenCalled();
	});


	it.each([
		'/admin/instances',
		'/admin/volumes',
		'/admin/libraries',
		'/admin/topology',
		'/admin/secrets',
		'/admin/monitoring',
		'/admin/services',
		'/admin/users',
	])('serves administrator tutorial route %s without redirecting', async (path) => {
		const { handle } = await loadHandle();
		const request = createRequest(`http://frontend.example.com${path}?tutorial=admin`);

		const response = await handle({ event: request.event, resolve: request.resolve });

		expect(response.status).toBe(200);
		expect(request.resolve).toHaveBeenCalledOnce();
		expect(request.event.locals).toMatchObject({
			mockup: { active: true, profile: 'admin', homePath: '/admin' },
		});
	});

	it('redirects an administrator near-prefix route to the administrator home', async () => {
		const { handle } = await loadHandle();
		const request = createRequest('http://frontend.example.com/admin/instances-near-prefix?tutorial=admin');

		const response = await handle({ event: request.event, resolve: request.resolve });

		expect(response.status).toBe(302);
		expect(response.headers.get('Location')).toBe('/admin?tutorial=admin');
		expect(request.resolve).not.toHaveBeenCalled();
	});
	it('keeps the profile allowlist active when a real session cookie is also present', async () => {
		const { handle } = await loadHandle();
		const request = createRequest(
			'http://frontend.example.com/admin?tutorial=on',
			{ afterglow_session: '1' },
		);

		const response = await handle({ event: request.event, resolve: request.resolve });

		expect(response.status).toBe(302);
		expect(response.headers.get('Location')).toBe('/dashboard?tutorial=on');
		expect(request.resolve).not.toHaveBeenCalled();
	});
});

// Authenticated navigation helper: cookies and Accept are configurable, and `event.fetch` is observable.
function createNavRequest(url: string, { accept = 'text/html', cookies = {} as CookieJar } = {}) {
	const jar = { ...cookies };
	const cookieApi = {
		get: vi.fn((name: string) => jar[name]),
		set: vi.fn((name: string, value: string) => {
			jar[name] = value;
		}),
		delete: vi.fn((name: string) => {
			delete jar[name];
		}),
	};
	const fetch = vi.fn(async (path: string) =>
		path === '/'
			? new Response('<html>APP SHELL</html>', { status: 200 })
			: new Response('x', { status: 404 }),
	);
	const event = {
		url: new URL(url),
		locals: {},
		cookies: cookieApi,
		route: { id: null },
		request: new Request(url, { headers: { accept } }),
		fetch,
	} as unknown as Parameters<Handle>[0]['event'];
	return { event, fetch };
}

const SESSION = { afterglow_session: '1' };

describe('hooks.server authenticated 404', () => {
	// Serving the home shell for a 404 rendered the landing page (or, below the first path segment,
	// an unstyled page whose relative `./_app` assets 404) instead of the error boundary.
	it.each(['/zz-missing', '/dashboard/zz-missing', '/dashboard/chat/projects/abc'])(
		'keeps the rendered 404 for a logged-in html navigation to %s', async (path) => {
			const { handle } = await loadHandle();
			const { event, fetch } = createNavRequest(`http://f.example.com${path}`, { cookies: SESSION });
			const resolve = vi.fn(async () => new Response('error page', { status: 404, headers: new Headers() }));

			const response = await handle({ event, resolve });

			expect(response.status).toBe(404);
			expect(await response.text()).toBe('error page');
			expect(response.headers.get('X-Frame-Options')).toBe('DENY');
			expect(fetch).not.toHaveBeenCalled();
		},
	);

	it('keeps 404 for data requests (Accept: application/json)', async () => {
		const { handle } = await loadHandle();
		const { event, fetch } = createNavRequest('http://f.example.com/dashboard/deep', {
			accept: 'application/json',
			cookies: SESSION,
		});
		const resolve = vi.fn(async () => new Response('nf', { status: 404, headers: new Headers() }));

		const response = await handle({ event, resolve });

		expect(response.status).toBe(404);
		expect(fetch).not.toHaveBeenCalled();
	});

	it('keeps 404 for __data.json navigation', async () => {
		const { handle } = await loadHandle();
		const { event, fetch } = createNavRequest('http://f.example.com/dashboard/__data.json', { cookies: SESSION });
		const resolve = vi.fn(async () => new Response('nf', { status: 404, headers: new Headers() }));

		const response = await handle({ event, resolve });

		expect(response.status).toBe(404);
		expect(fetch).not.toHaveBeenCalled();
	});

	it('keeps 404 for backend-forwarded prefixes (/api, /v1, /.well-known)', async () => {
		const { handle } = await loadHandle();
		for (const path of ['/api/v1/x', '/v1/chat/completions', '/.well-known/oauth-protected-resource/api/v1/mcp']) {
			const { event, fetch } = createNavRequest(`http://f.example.com${path}`, { cookies: SESSION });
			const resolve = vi.fn(async () => new Response('nf', { status: 404, headers: new Headers() }));
			const response = await handle({ event, resolve });
			expect(response.status).toBe(404);
			expect(fetch).not.toHaveBeenCalled();
		}
	});

	it('does not fall back when the route resolves 200', async () => {
		const { handle } = await loadHandle();
		const { event, fetch } = createNavRequest('http://f.example.com/dashboard', { cookies: SESSION });
		const resolve = vi.fn(async () => new Response('ok', { status: 200, headers: new Headers() }));

		const response = await handle({ event, resolve });

		expect(response.status).toBe(200);
		expect(fetch).not.toHaveBeenCalled();
	});
});


describe('development live picker CSP boundary', () => {
	it.each([false, true])('preserves runtime origins and gates the picker when dev=%s', async (development) => {
		vi.doMock('$app/env', () => ({ dev: development }));
		const { handle } = await loadHandle();
		const request = createRequest('http://frontend.example.com/login');
		const response = await handle({ event: request.event, resolve: request.resolve });
		const policy = response.headers.get('Content-Security-Policy')!;
		const directives = new Map(policy.split(';').map((part) => {
			const [name, ...sources] = part.trim().split(/\s+/);
			return [name, sources];
		}));
		for (const name of ['script-src', 'connect-src']) {
			expect(directives.get(name)!.includes('http://localhost:8400')).toBe(development);
			expect(directives.get(name)).not.toContain('*');
			expect(directives.get(name)).not.toContain("'unsafe-inline'");
		}
		expect(directives.get('connect-src')).toEqual([
			"'self'", 'https://api.example.com', 'wss://api.example.com',
			...(development ? ['http://localhost:8400'] : []),
		]);
		expect(directives.get('img-src')).not.toContain('http://localhost:8400');
		expect(directives.get('frame-src')).not.toContain('http://localhost:8400');
		// Grafana sends a frame without a session to its sign-in provider and back.
		expect(directives.get('frame-src')).toEqual(["'self'", 'https://grafana.example.com', 'https://gitlab.example.com']);
	});
});

describe('response header budget', () => {
	// The ingress HAProxy answers 502 once a response header block passes its ~15 KB buffer; a page's
	// SvelteKit `Link` preload header alone reached 14.8 KB (rel=modulepreload/preload per module and CSS).
	const preloadLinks = () => Array.from({ length: 220 }, (_, index) =>
		`</_app/immutable/chunks/chunk-${index}.js>; rel="modulepreload"; nopush`).join(', ');
	const headerBytes = (response: Response) => [...response.headers].reduce((sum, [name, value]) => sum + name.length + value.length + 4, 0);

	it.each([
		['a public page', 'http://frontend.example.com/login', {} as CookieJar],
		['an authenticated page', 'http://frontend.example.com/dashboard/chat', SESSION],
	])('removes the preload Link header from %s and keeps the security headers', async (_name, url, cookies) => {
		const { handle } = await loadHandle();
		const { event } = createNavRequest(url, { cookies });
		const response = await handle({ event, resolve: async () => new Response('html', {
			headers: { link: preloadLinks(), 'Content-Security-Policy': "script-src 'self' 'nonce-page'" },
		}) });
		expect(response.status).toBe(200);
		expect(response.headers.has('link')).toBe(false);
		expect(response.headers.get('Content-Security-Policy')).toContain("'nonce-page'");
		expect(response.headers.get('X-Frame-Options')).toBe('DENY');
		expect(headerBytes(response)).toBeLessThan(4096);
	});

	it('removes the Link header from a logged-in 404 page', async () => {
		const { handle } = await loadHandle();
		const { event } = createNavRequest('http://f.example.com/dashboard/missing', { cookies: SESSION });
		const response = await handle({ event, resolve: async () => new Response('404', {
			status: 404, headers: { link: preloadLinks() },
		}) });
		expect(response.status).toBe(404);
		expect(response.headers.has('link')).toBe(false);
		expect(headerBytes(response)).toBeLessThan(4096);
	});
});

describe('generated CSP preservation', () => {
	it.each(["'nonce-rendered-page'", "'sha256-rendered-page'"])(
		'keeps SvelteKit script authorization %s and runtime allowlists', async (source) => {
			const { handle } = await loadHandle();
			const request = createRequest('http://frontend.example.com/login');
			const response = await handle({ event: request.event, resolve: async () => new Response('html', {
				headers: { 'Content-Security-Policy': `script-src 'self' ${source}` },
			}) });
			const policy = response.headers.get('Content-Security-Policy')!;
			expect(policy).toContain(`script-src 'self' ${source}`);
			expect(policy).not.toContain("script-src 'self' 'unsafe-inline'");
			expect(policy).toContain("connect-src 'self' https://api.example.com wss://api.example.com");
		},
	);
});

describe('traffic reporter hook integration', () => {
	it('observes early login redirects without changing authentication behavior or trusting forwarded addresses', async () => {
		const send = vi.fn<typeof fetch>(async () => new Response(null, { status: 202 }));
		vi.stubGlobal('fetch', send);
		const { handle } = await loadHandle(true);
		const { event, resolve } = createRequest('http://frontend.example.com/admin/instances/private?secret=value', {}, '/admin/instances/[id]');
		const response = await handle({ event, resolve });
		expect(response.status).toBe(302); expect(response.headers.get('location')).toBe('/login'); expect(resolve).not.toHaveBeenCalled();
		expect(event.getClientAddress).not.toHaveBeenCalled(); expect(send).toHaveBeenCalledTimes(1);
		const payload = JSON.parse(send.mock.calls[0][1]!.body as string);
		expect(payload).toMatchObject({ schema_version: 2, status: 302, route: '/admin', peer_ip: null, peer_verified: false, forwarded_for: null, request_bytes: null, response_bytes: 0, pageview: false });
		expect(JSON.stringify(payload)).not.toMatch(/private|secret|cookie/);
	});
	it('passes through rendered HTML bytes and generated CSP before nonblocking ingest', async () => {
		const send = vi.fn<typeof fetch>(async () => new Response(null, { status: 202 }));
		vi.stubGlobal('fetch', send);
		const { handle } = await loadHandle(true);
		const { event } = createRequest('http://frontend.example.com/login', {}, '/login');
		const response = await handle({ event, resolve: async () => new Response('한글', { headers: {
			'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': "script-src 'self' 'nonce-original'",
		} }) });
		expect(send).not.toHaveBeenCalled(); expect(response.headers.get('Content-Security-Policy')).toContain("'nonce-original'");
		expect(response.headers.get('X-Content-Type-Options')).toBe('nosniff'); expect(await response.text()).toBe('한글');
		expect(JSON.parse(send.mock.calls[0][1]!.body as string)).toMatchObject({ route: '/login', status: 200, response_bytes: 6, pageview: true });
	});
});

describe('traffic reporter disabled', () => {
	it('passes the unchanged unauthenticated redirect and security headers without any transport', async () => {
		const send = vi.fn<typeof fetch>();
		vi.stubGlobal('fetch', send);
		const { handle } = await loadHandle(false);
		const unauthenticated = createRequest('http://frontend.example.com/dashboard');
		const redirected = await handle({ event: unauthenticated.event, resolve: unauthenticated.resolve });
		expect(redirected.status).toBe(302); expect(redirected.headers.get('location')).toBe('/login');
		const publicRequest = createRequest('http://frontend.example.com/login');
		const response = await handle({ event: publicRequest.event, resolve: publicRequest.resolve });
		expect(response.headers.get('X-Frame-Options')).toBe('DENY'); expect(await response.text()).toBe('ok');
		expect(send).not.toHaveBeenCalled(); expect(publicRequest.event.getClientAddress).not.toHaveBeenCalled();
	});
});

describe('portable source authentication redirects', () => {
	it.each(['/lumen/sources/runs/run-1/citation-1', '/lumen/sources/assets/e83a2892-41f0-4ca2-a453-4e23118f32ba'])('retains only the canonical source path through login: %s', async (path) => {
		const { handle } = await loadHandle();
		const request = createRequest(`https://frontend.example.com${path}?ignored=secret`, {}, path);
		const response = await handle({ event: request.event, resolve: request.resolve });
		expect(response.status).toBe(302);
		expect(response.headers.get('Location')).toBe(`/login?lumen_source=${encodeURIComponent(path)}`);
		expect(response.headers.get('Location')).not.toContain('secret');
		expect(request.resolve).not.toHaveBeenCalled();
	});
	it('does not turn malformed source-like paths into login return targets', async () => {
		const { handle } = await loadHandle();
		const request = createRequest('https://frontend.example.com/lumen/sources/runs/run-1/%252e%252e');
		const response = await handle({ event: request.event, resolve: request.resolve });
		expect(response.headers.get('Location')).toBe('/login');
	});
});

describe('hooks.server unexpected error reporting', () => {
	it('logs a server fault once with a reference the page can show, without the query string', async () => {
		const { handleError } = await loadHandle();
		const log = vi.spyOn(console, 'error').mockImplementation(() => {});
		const { event } = createRequest('http://frontend.example.com/dashboard/compute?token=secret', {}, '/dashboard/compute');

		const body = await handleError({ kind: 'unknown', error: new TypeError('boom'), event });

		expect(body?.errorId).toMatch(/^[0-9a-f]{12}$/);
		expect(body?.message).toBe(`Internal Error · ref ${body?.errorId}`);
		expect(log).toHaveBeenCalledOnce();
		const line = JSON.parse(String(log.mock.calls[0][0]));
		expect(line).toMatchObject({
			error_id: body?.errorId,
			status: 500,
			path: '/dashboard/compute',
			route_id: '/dashboard/compute',
			error_type: 'TypeError',
			error_message: 'boom',
		});
		expect(JSON.stringify(line)).not.toContain('secret');
		log.mockRestore();
	});

	it('does not log or tag an unmatched route', async () => {
		const { handleError } = await loadHandle();
		const log = vi.spyOn(console, 'error').mockImplementation(() => {});
		const { event } = createRequest('http://frontend.example.com/missing', {}, null);

		const body = await handleError({ kind: 'framework', error: { status: 404, message: 'Not Found' }, event });

		expect(body).toBeUndefined();
		expect(log).not.toHaveBeenCalled();
		log.mockRestore();
	});

	it('leaves an error raised with error() to its own body, even a server status', async () => {
		const { handleError } = await loadHandle();
		const log = vi.spyOn(console, 'error').mockImplementation(() => {});
		const { event } = createRequest('http://frontend.example.com/dashboard', {}, '/dashboard');

		const body = await handleError({ kind: 'app', error: { status: 503, message: 'Unavailable' }, event });

		expect(body).toBeUndefined();
		expect(log).not.toHaveBeenCalled();
		log.mockRestore();
	});
});
