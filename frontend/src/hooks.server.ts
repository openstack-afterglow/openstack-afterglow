import type { Handle, HandleServerError } from '@sveltejs/kit/hooks';
import { dev } from '$app/env';
import { createTrafficReporter, reporterConfig } from '$lib/server/trafficReporter';
import { loadPublicSiteConfig } from '$lib/server/config';
import type { PublicSiteConfig } from '$lib/types/siteConfig';
import { LOCALE_COOKIE, LOCALE_COOKIE_MAX_AGE_SECONDS, isLocale, resolveLocale } from '$lib/i18n/locales';
import { isReadingPath } from '$lib/docs/paths';
import { docsLocaleFromUrl } from '$lib/docs/locales';
import { lumenSourceLoginPath } from '$lib/utils/lumenSourceNavigation';
import { isReportableStatus, newErrorId, unexpectedErrorLogLine } from '$lib/utils/unexpectedError';
import {
	MOCKUP_COOKIE,
	MOCKUP_QUERY_KEY,
	buildMockupSession,
	getMockupHomePath,
	inactiveMockupSession,
	isMockupPathAllowed,
	isMockupProfileId,
} from '$lib/mockup/contracts';

const impeccableLiveDev = dev ? ' http://localhost:8400' : '';

// 인증 없이 접근 가능한 경로
const PUBLIC_PATHS = [
	'/', '/login', '/logout', '/signup', '/recover', '/auth/callback', '/health', '/oauth/mcp/authorize',
	'/install/lumen.sh', '/install/lumen.ps1', '/install-gpu-monitoring.sh',
];
// Token-bearing links; the token is the only authority and is checked by the API.
const PUBLIC_PREFIXES = ['/invitations/', '/registrations/', '/recover/'];
// Console-log popups need the client shell to request peer auth before SSR redirects.
const CONSOLE_LOG_BOOTSTRAP_PATH = /^\/dashboard\/compute\/instances\/[^/]+\/console-log$/;


// 정적 파일로 판단할 확장자 패턴
const STATIC_EXT = /\.(js|css|svg|png|jpg|jpeg|ico|woff2?|ttf|eot|map|webp|gif)$/;

// API는 HTTP fetch와 같은 origin의 WebSocket terminal transport를 사용한다.
// S3는 presigned HTTP(S) upload만 허용한다.
function buildConnectSrc(siteConfig: PublicSiteConfig): string {
	const parts = new Set(["'self'"]);
	const apiBase = siteConfig.runtime.api_base;
	for (const raw of [apiBase, siteConfig.runtime.s3_base]) {
		if (!raw) continue;
		addOrigin(parts, raw);
	}
	if (apiBase) {
		try {
			const websocket = new URL(apiBase);
			if (websocket.protocol === 'http:' || websocket.protocol === 'https:') {
				websocket.protocol = websocket.protocol === 'https:' ? 'wss:' : 'ws:';
				parts.add(websocket.origin);
			}
		} catch {
			// Relative API paths stay covered by 'self'.
		}
	}
	return [...parts].join(' ');
}

function addOrigin(parts: Set<string>, raw: string): void {
	if (!raw) return;
	try {
		const url = new URL(raw);
		if (url.protocol === 'http:' || url.protocol === 'https:') {
			parts.add(url.origin);
		}
	} catch {
		// Relative paths stay covered by 'self'.
	}
}

function buildImgSrc(siteConfig: PublicSiteConfig): string {
	const parts = new Set(["'self'", 'data:', 'blob:', 'https://www.gravatar.com']);
	for (const raw of [
		siteConfig.runtime.api_base,
		siteConfig.logo_path,
		siteConfig.logo_dark_path,
		siteConfig.logo_light_path,
		siteConfig.favicon_path,
	]) {
		addOrigin(parts, raw);
	}
	return [...parts].join(' ');
}

// frame-src에 Grafana/LibreChat origin 추가 (iframe 임베드 허용).
// The browser checks every redirect of a frame, so the provider that signs in to Grafana belongs here as well.
function buildFrameSrc(siteConfig: PublicSiteConfig): string {
	const parts = new Set(["'self'"]);
	for (const raw of [siteConfig.runtime.grafana_base, siteConfig.runtime.grafana_sign_in_base ?? '', siteConfig.runtime.librechat_base]) {
		addOrigin(parts, raw);
	}
	return [...parts].join(' ');
}

// Keep SvelteKit's generated script nonce/hash while extending runtime resource origins.
function applySecurityHeaders(response: Response, securityHeaders: Record<string, string>): void {
	// SvelteKit repeats every module and stylesheet preload of a page in a `Link` response header (14 KB on
	// the larger pages) although the same hints are already in the document <head>. The ingress HAProxy
	// rejects a response whose header block exceeds its buffer (about 15 KB) with "502 Bad Gateway", so
	// pages whose header grew past it could not be loaded at all. The header is only an early hint
	// ("nopush": no server push), so it is removed rather than trimmed.
	response.headers.delete('link');
	const generatedCsp = response.headers.get('Content-Security-Policy');
	for (const [key, value] of Object.entries(securityHeaders)) response.headers.set(key, value);
	if (!generatedCsp) return;
	const directives = new Map<string, string>();
	for (const policy of [securityHeaders['Content-Security-Policy'], generatedCsp]) {
		for (const directive of policy.split(';')) {
			const value = directive.trim();
			if (value) directives.set(value.split(/\s+/, 1)[0], value);
		}
	}
	for (const directive of securityHeaders['Content-Security-Policy'].split(';')) {
		const value = directive.trim();
		const name = value.split(/\s+/, 1)[0];
		if (['connect-src', 'img-src', 'frame-src'].includes(name)) directives.set(name, value);
	}
	response.headers.set('Content-Security-Policy', [...directives.values()].join('; '));
}

// 모든 응답에 추가할 보안 헤더
function buildSecurityHeaders(siteConfig: PublicSiteConfig): Record<string, string> {
	return {
		'X-Frame-Options': 'DENY',
		'X-Content-Type-Options': 'nosniff',
		'Referrer-Policy': 'strict-origin-when-cross-origin',
		'Permissions-Policy': 'camera=(), microphone=(self), geolocation=()',
		'X-XSS-Protection': '0',
		'Strict-Transport-Security': 'max-age=31536000; includeSubDomains',
		// Inline styles support Svelte transitions; scripts require SvelteKit-generated nonces/hashes.
		'Content-Security-Policy':
			`default-src 'self'; ` +
			`script-src 'self'${impeccableLiveDev}; ` +
			`style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; ` +
			`img-src ${buildImgSrc(siteConfig)}; ` +
			// Audio Studio plays only browser-created object URLs (authenticated downloads, local files); no remote media.
			`media-src 'self' blob:; ` +
			`connect-src ${buildConnectSrc(siteConfig)}${impeccableLiveDev}; ` +
			// KaTeX's CSS inlines its small woff2 files as data: URIs; fonts cannot execute code.
			`font-src 'self' data: https://fonts.gstatic.com; ` +
			`frame-src ${buildFrameSrc(siteConfig)}; ` +
			`frame-ancestors 'none'`,
	};
}

const securityHandle: Handle = async ({ event, resolve: resolveEvent }) => {
	const siteConfig = loadPublicSiteConfig();
	const securityHeaders = buildSecurityHeaders(siteConfig);
	event.locals.siteConfig = siteConfig;
	const preference = resolveLocale(event.cookies.get(LOCALE_COOKIE));
	const isDocumentation = isReadingPath(event.url.pathname);
	const locale = isDocumentation ? docsLocaleFromUrl(event.url, preference) : preference;
	// Full document requests also support language selection without JavaScript.
	// Data requests may be preloads: persist them only when the client renders the navigation.
	if (isDocumentation && isLocale(event.url.searchParams.get('lang')) && !event.isDataRequest) {
		event.cookies.set(LOCALE_COOKIE, locale, {
			path: '/',
			maxAge: LOCALE_COOKIE_MAX_AGE_SECONDS,
			sameSite: 'lax',
			httpOnly: false,
			secure: event.url.protocol === 'https:',
		});
	}
	event.locals.locale = locale;
	const resolve = (target: typeof event) =>
		resolveEvent(target, { transformPageChunk: ({ html }) => html.replace('%afterglow.lang%', locale) });
	const path = event.url.pathname;
	// One-use codes and onboarding tokens travel in these URLs; never leak them via Referer.
	if (
		path === '/oauth/mcp/authorize'
		|| path === '/auth/callback'
		|| path === '/signup' || path === '/recover'
		|| PUBLIC_PREFIXES.some((prefix) => path.startsWith(prefix))
	) securityHeaders['Referrer-Policy'] = 'no-referrer';

	const requestedMockup = event.url.searchParams.get(MOCKUP_QUERY_KEY);
	let mockup = inactiveMockupSession();
	if (isMockupProfileId(requestedMockup)) {
		// Mockup activation is bootstrapped by the explicit query only. The client
		// keeps the profile in sessionStorage so one tab cannot contaminate another.
		mockup = buildMockupSession(requestedMockup);
	} else if (requestedMockup === 'off') {
		event.cookies.delete(MOCKUP_COOKIE, { path: '/' });
	} else {
		// Clear legacy persisted cookies; they must never activate mockup mode.
		if (event.cookies.get(MOCKUP_COOKIE)) event.cookies.delete(MOCKUP_COOKIE, { path: '/' });
	}
	event.locals.mockup = mockup;
	if (mockup.profile && event.route.id !== null && !isMockupPathAllowed(mockup.profile, path)) {
		return new Response(null, {
			status: 302,
			headers: { Location: `${getMockupHomePath(mockup.profile)}?${MOCKUP_QUERY_KEY}=${mockup.profile}` },
		});
	}

	if (
		PUBLIC_PATHS.includes(path) ||
		PUBLIC_PREFIXES.some((prefix) => path.startsWith(prefix) && path.length > prefix.length) ||
		CONSOLE_LOG_BOOTSTRAP_PATH.test(path) ||
		isReadingPath(path) ||
		path.startsWith('/_app/') ||
		path.startsWith('/favicon') ||
		path.startsWith('/logo') ||
		STATIC_EXT.test(path)
	) {
		const response = await resolve(event);
		applySecurityHeaders(response, securityHeaders);
		return response;
	}

	// 서버 사이드에서는 tab sessionStorage에 접근할 수 없으므로,
	// 클라이언트의 auth.ts에서 설정한 마커 쿠키로 로그인 여부를 판단.
	// (토큰 자체는 쿠키에 없으므로 쿠키 탈취 시 실제 API 호출은 불가)
	if (mockup.profile) {
		if (isMockupPathAllowed(mockup.profile, path)) {
			const response = await resolve(event);
			applySecurityHeaders(response, securityHeaders);
			return response;
		}
		return new Response(null, {
			status: 302,
			headers: { Location: `${getMockupHomePath(mockup.profile)}?${MOCKUP_QUERY_KEY}=${mockup.profile}` },
		});
	}

	const sessionCookie = event.cookies.get('afterglow_session');
	if (!sessionCookie) {
		return new Response(null, {
			status: 302,
			headers: { Location: lumenSourceLoginPath(path) },
		});
	}

	// A 404 reaches the browser as a 404: the root error boundary renders it inside the requested URL.
	// Every route's 404 is independent of client-only credentials, so no app-shell substitution is needed.
	const response = await resolve(event);

	applySecurityHeaders(response, securityHeaders);
	return response;
};

// Outer reporter observes every security-hook exit; transformPageChunk stays on the real resolve.
const trafficHandle = createTrafficReporter(reporterConfig(process.env));
export const handle: Handle = ({ event, resolve }) =>
	trafficHandle({ event, resolve: async (inner) => securityHandle({ event: inner, resolve }) });

// Unexpected faults get a reference that appears both on the error page and in the log line, so a user's
// report can be matched to the stack trace. The page itself never shows the exception text.
export const handleError: HandleServerError = (caught) => {
	// SvelteKit 3 also reports errors thrown with `error(...)`; those keep their own body.
	if (caught.kind === 'app' || caught.kind === 'validation') return;
	const { error, event } = caught;
	const { status, message } = caught.kind === 'framework' ? caught.error : { status: 500, message: 'Internal Error' };
	if (!isReportableStatus(status)) return;
	const errorId = newErrorId();
	console.error(unexpectedErrorLogLine({
		errorId,
		status,
		method: event.request.method,
		path: event.url.pathname,
		routeId: event.route.id,
		error,
	}));
	// `message` also fills src/error.html, the static fallback that has no access to `errorId`.
	return { message: `${message} · ref ${errorId}`, errorId };
};
