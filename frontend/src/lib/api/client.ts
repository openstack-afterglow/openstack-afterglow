import { browser } from '$app/environment';
import { get } from 'svelte/store';
import { siteConfig } from '$lib/config/site';
import { auth, authRestoring, clearSessionMarker, getAuthVerificationEpoch, hasSessionMarker, isMockAuthActive, logoutInProgress, projectSwitching, recordAuthServiceFailure, requestSharedAuth, setAuth, setLoginAuth } from '$lib/stores/auth';
import type { AuthState } from '$lib/stores/auth';
import { refreshAuthState, restoredAuthState, sessionScopeKey, type SessionStateUpdate } from '$lib/utils/authSession';
import { ApiError, decodeBookingQuota, decodeImagePricingNotReady, decodeProviderCallbackError, decodeSecondFactorTickets, type ImagePricingNotReady, type ProviderEntryTicket, type ProviderSignupTicket } from '$lib/api/errors';
import { holdSecondFactorResult, secondFactorResultPending } from '$lib/stores/secondFactorResult';
import { isReadingPath } from '$lib/docs/paths';
import { t as tt } from '$lib/i18n/ns/tutorial';
import { observeTourRequest } from '$lib/tutorial/requestObserver';
import { t } from '$lib/i18n/ns/shared';
import {
	getActiveMockupProfile,
	maybeMockBlob,
	maybeMockChatResponse,
	maybeMockJson,
	maybeMockK3sStream,
	symbolNoMatch,
} from '$lib/mockup/transport';
import {
	getMockupRevision,
	onMockupRevisionChange,
} from '$lib/mockup/state';
import type { MockupProfileId } from '$lib/mockup/contracts';
import { beginExperienceRequest, experienceRequest, experienceRequestReference, recordExperience, type ExperienceContext } from '$lib/utils/experience';
import { publishMutation, publishRead } from '$lib/operations/events';
export { ApiError } from '$lib/api/errors';

function stripTrailingSlash(value: string): string {
	return value.replace(/\/+$/, '');
}

function browserFallbackBaseUrl(): string {
	if (typeof window === 'undefined') return 'http://localhost:8000';
	return `${window.location.protocol}//${window.location.hostname}:8000`;
}

// 브라우저에서 직접 접근하는 Backend 주소
// afterglow.conf의 [app] frontend_base_url/backend_port 조합에서 런타임 주입
export function getBaseUrl(): string {
	const configured = get(siteConfig).runtime.api_base;
	return stripTrailingSlash(configured || browserFallbackBaseUrl());
}

export function getWebSocketUrl(path: string): string {
	const base = new URL(getBaseUrl() || (typeof window === 'undefined' ? 'http://localhost' : window.location.origin));
	base.protocol = base.protocol === 'https:' ? 'wss:' : 'ws:';
	return new URL(path, base).toString();
}


function formatErrorDetail(body: unknown, fallback: string): string {
	if (!body || typeof body !== 'object') return fallback;
	const detail = (body as { detail?: unknown }).detail;
	if (typeof detail === 'string') return detail;
	if (Array.isArray(detail)) {
		return detail
			.map((item) => {
				if (!item || typeof item !== 'object') return String(item);
				const record = item as { loc?: unknown; msg?: unknown };
				const loc = Array.isArray(record.loc) ? record.loc.join('.') : '';
				const msg = typeof record.msg === 'string' ? record.msg : JSON.stringify(item);
				return loc ? `${loc}: ${msg}` : msg;
			})
			.join('; ');
	}
	if (detail && typeof detail === 'object') {
		return 'message' in detail && typeof detail.message === 'string' ? detail.message : JSON.stringify(detail);
	}
	return JSON.stringify(body);
}

// 동시 다수 요청이 401 받을 때 redirect 중복 호출 방지
let _redirectingTo401 = false;
// /api/admin/ 403 핸들러 중복 호출 방지
let _handling403Admin = false;
// 동시 다수 요청이 토큰 refresh를 중복 호출하지 않도록 직렬화
let _refreshPromise: Promise<string | null> | null = null;
let _sessionRevocationInProgress = false;
const AUTH_PUBLIC_PATHS: Record<string, true> = { '/': true, '/login': true, '/logout': true, '/signup': true, '/recover': true, '/auth/callback': true };
const AUTH_PUBLIC_PREFIXES = ['/invitations/', '/registrations/', '/recover/'];

function isAuthPublicPath(pathname: string): boolean {
	return AUTH_PUBLIC_PATHS[pathname] === true
		|| AUTH_PUBLIC_PREFIXES.some((prefix) => pathname.startsWith(prefix))
		|| isReadingPath(pathname);
}


/**
 * /api/v1/admin/ 경로의 Afterglow 관리자 권한 거절만 강등 + /dashboard로 이동.
 * one-shot 가드로 무한 루프 방지.
 */
async function handleAdminForbidden(): Promise<void> {
	if (typeof window === 'undefined') return;
	if (_handling403Admin) return;
	if (!window.location.pathname.startsWith('/admin')) return;
	_handling403Admin = true;
	try {
		const [{ auth }, { goto }] = await Promise.all([
			import('$lib/stores/auth'),
			import('$app/navigation'),
		]);
		auth.update((s) => ({ ...s, isSystemAdmin: false }));
		await goto('/dashboard');
	} catch {
		window.location.href = '/dashboard';
	} finally {
		setTimeout(() => { _handling403Admin = false; }, 5000);
	}
}


/**
 * 401 응답 시 인증 상태 정리 + 로그인 페이지(/login)로 자동 redirect.
 */
async function handleUnauthorized(): Promise<void> {
	if (typeof window === 'undefined') return;
	if (_redirectingTo401 || get(logoutInProgress) || get(secondFactorResultPending)) return;

	// Mark synchronously before any import or refresh wait so concurrent 401s
	// cannot run a competing clear-and-redirect sequence.
	_redirectingTo401 = true;
	const rejectedToken = get(auth).token;
	const rejectedEpoch = getAuthVerificationEpoch();
	try {
		if (_refreshPromise) {
			try {
				const recovered = await _refreshPromise;
				if (recovered) return;
			} catch {
				return;
			}
		}

		if (get(logoutInProgress)) return;
		const [{ clearAuth }, { goto }] = await Promise.all([
			import('$lib/stores/auth'),
			import('$app/navigation'),
		]);
		if (get(secondFactorResultPending) || get(logoutInProgress) || get(auth).token !== rejectedToken || getAuthVerificationEpoch() !== rejectedEpoch) return;
		// A stale duplicated tab must not revoke another tab's healthy rotated credentials.
		clearAuth({ broadcast: false });
		if (!isAuthPublicPath(window.location.pathname)) await goto('/login', { replaceState: true });
	} catch {
		if (!get(secondFactorResultPending) && !get(logoutInProgress) && (!get(auth).token || getAuthVerificationEpoch() === rejectedEpoch) && !isAuthPublicPath(window.location.pathname)) window.location.replace('/login');
	} finally {
		setTimeout(() => { _redirectingTo401 = false; }, 1000);
	}
}

/**
 * HttpOnly refresh cookie로 새 access JWT를 발급. 성공하면 새 access token 반환, 401/인증 누락 시 null, 503/429/네트워크 오류 시 ApiError/예외 발생.
 * 동시 호출은 하나의 Promise로 합산(coalescing)하고, 탭 간에는 Web Lock으로 직렬화한다.
 */
type RefreshSettledFailure =
	| { kind: 'terminal'; accessToken: string | null | undefined; epoch: number }
	| { kind: 'retryable'; accessToken: string | null | undefined; epoch: number; error: unknown; retryAt: number };

let _refreshSettledFailure: RefreshSettledFailure | null = null;
let nonExtendingRefresh: { token: string; epoch: number; expiresAt: number } | null = null;

const REFRESH_LOCK = 'afterglow-auth-refresh';
// A peer tab answers over BroadcastChannel almost immediately; a cookie refresh rotates.
const PEER_SESSION_WAIT_MS = 250;

/** One tab at a time rotates the shared cookie; waiters then adopt the broadcast result. */
async function withRefreshLock<T>(fn: () => Promise<T>): Promise<T> {
	const locks = typeof navigator === 'undefined' ? undefined : navigator.locks;
	return locks ? await locks.request(REFRESH_LOCK, fn) : fn();
}

function postRefresh(): Promise<Response> {
	return fetch(`${getBaseUrl()}/api/v1/auth/refresh`, {
		method: 'POST',
		credentials: 'include',
		signal: AbortSignal.timeout(15_000),
	});
}

const DEFAULT_REFRESH_RETRY_COOLDOWN_MS = 5_000;
const MAX_REFRESH_RETRY_COOLDOWN_MS = 60_000;

function computeRetryAt(retryAfterHeader: string | null | undefined, now: number): number {
	if (!retryAfterHeader) {
		return now + DEFAULT_REFRESH_RETRY_COOLDOWN_MS;
	}
	const trimmed = retryAfterHeader.trim();
	let guidanceMs: number | null = null;
	const numericSeconds = Number(trimmed);
	if (!isNaN(numericSeconds) && numericSeconds >= 0) {
		guidanceMs = Math.round(numericSeconds * 1000);
	} else {
		const parsedDate = Date.parse(trimmed);
		if (!isNaN(parsedDate)) {
			guidanceMs = parsedDate - now;
		}
	}

	if (guidanceMs === null || isNaN(guidanceMs)) {
		return now + DEFAULT_REFRESH_RETRY_COOLDOWN_MS;
	}

	const effectiveCooldownMs = Math.min(
		MAX_REFRESH_RETRY_COOLDOWN_MS,
		Math.max(DEFAULT_REFRESH_RETRY_COOLDOWN_MS, guidanceMs)
	);
	return now + effectiveCooldownMs;
}

async function tryRefresh({ allowDuringRevocation = false, allowDuringScopeChange = false, preflight = false }: { allowDuringRevocation?: boolean; allowDuringScopeChange?: boolean; preflight?: boolean } = {}): Promise<string | null> {
	if (get(secondFactorResultPending) || (_sessionRevocationInProgress && !allowDuringRevocation)) return null;
	if (_refreshPromise) return _refreshPromise;
	if (get(projectSwitching) && !allowDuringScopeChange) {
		const previous = get(auth);
		const epoch = getAuthVerificationEpoch();
		await waitForScopeChange();
		const current = get(auth);
		if (getAuthVerificationEpoch() !== epoch || current.token !== previous.token) return current.token;
		return tryRefresh({ allowDuringRevocation, preflight });
	}
	const state = get(auth);
	const epoch = getAuthVerificationEpoch();
	// A marker-only skip must not become the shared promise for a real 401 recovery.
	if (preflight && nonExtendingRefresh?.token === state.token && nonExtendingRefresh.epoch === epoch
		&& nonExtendingRefresh.expiresAt === state.accessExpiresAt
		&& nonExtendingRefresh.expiresAt > Math.floor(Date.now() / 1000)) return state.token;
	// The lock spans rotation and publication, so a waiting tab sees the adopted token.
	_refreshPromise = withRefreshLock(async () => {
		const ownsRefresh = () => getAuthVerificationEpoch() === epoch && get(auth).token === state.token;

		if (!state.token) return null;
		// A peer that rotated while this tab waited has already published the result.
		if (!ownsRefresh()) return get(auth).token;
		nonExtendingRefresh = null;

		if (_refreshSettledFailure) {
			if (_refreshSettledFailure.epoch === epoch && _refreshSettledFailure.accessToken === state.token) {
				if (_refreshSettledFailure.kind === 'terminal') {
					return null;
				}
				if (Date.now() < _refreshSettledFailure.retryAt) {
					throw _refreshSettledFailure.error;
				}
			}
			_refreshSettledFailure = null;
		}

		let res: Response;
		try {
			res = await postRefresh();
		} catch (err) {
			if (!ownsRefresh()) return get(auth).token;
			_refreshSettledFailure = {
				kind: 'retryable',
				accessToken: state.token,
				epoch,
				error: err,
				retryAt: Date.now() + DEFAULT_REFRESH_RETRY_COOLDOWN_MS,
			};
			if (state.token) recordAuthServiceFailure(state.token, _refreshSettledFailure.retryAt);
			throw err;
		}

		if (!ownsRefresh()) return get(auth).token;

		if (!res.ok) {
			// 401 (invalid session) and 403 (domain login policy revoked: method, provider
			// or email no longer allowed) end the session; outages and 429 stay recoverable.
			// 404: the bound domain or provider no longer exists (domain_not_found / provider_not_found).
			if (res.status === 401 || res.status === 403 || res.status === 404) {
				_refreshSettledFailure = {
					kind: 'terminal',
					accessToken: state.token,
					epoch,
				};
				return null;
			}
			let detail = res.statusText;
			try {
				const body = await res.json();
				detail = formatErrorDetail(body, res.statusText);
			} catch {
				detail = await res.text().catch(() => res.statusText);
			}
			if (!ownsRefresh()) return get(auth).token;
			const err = new ApiError(res.status, detail);
			const retryAfterHeader = res.headers?.get?.('Retry-After') ?? res.headers?.get?.('retry-after');
			const retryAt = res.status === 429
				? computeRetryAt(retryAfterHeader, Date.now())
				: Date.now() + DEFAULT_REFRESH_RETRY_COOLDOWN_MS;
			_refreshSettledFailure = {
				kind: 'retryable',
				accessToken: state.token,
				epoch,
				error: err,
				retryAt,
			};
			if (state.token) recordAuthServiceFailure(state.token, retryAt, { counted: res.status !== 429 });
			throw err;
		}

		const data = await res.json();
		const currentToken = get(auth).token;
		if (!ownsRefresh()) {
			_refreshSettledFailure = null;
			return currentToken ?? null;
		}
		let update: SessionStateUpdate;
		try {
			update = refreshAuthState(data, state);
		} catch {
			// A response without this session's bound domain is never published.
			_refreshSettledFailure = { kind: 'terminal', accessToken: state.token, epoch };
			return null;
		}
		const refreshedToken = update.token;
		setAuth(update);
		// Native/absolute deadlines cannot be extended. Do not rotate before
		// every subsequent read in the final two minutes; a real 401 still
		// forces fresh native verification, and actual expiry remains terminal.
		nonExtendingRefresh = update.accessExpiresAt && update.accessExpiresAt === state.accessExpiresAt
			&& update.accessExpiresAt <= Math.floor(Date.now() / 1000) + 120
			? { token: refreshedToken, epoch: getAuthVerificationEpoch(), expiresAt: update.accessExpiresAt }
			: null;
		_refreshSettledFailure = null;
		return refreshedToken;
	}).finally(() => { _refreshPromise = null; });
	return _refreshPromise;
}

/**
 * A tab without credentials joins the browser session: an open peer tab shares its
 * current state, otherwise the HttpOnly cookie is rotated once under the shared lock.
 */
export async function restoreBrowserSession(
	{ allowPeerWithoutMarker = false }: { allowPeerWithoutMarker?: boolean } = {},
): Promise<boolean> {
	if (!browser || isMockAuthActive() || get(logoutInProgress)) return false;
	if (get(auth).token) return true;
	const sessionMarker = hasSessionMarker();
	if (!sessionMarker && !allowPeerWithoutMarker) return false;
	authRestoring.set(true);
	try {
		if (await requestSharedAuth(PEER_SESSION_WAIT_MS)) return true;
		if (!sessionMarker) {
			return allowPeerWithoutMarker
				? await requestSharedAuth(PEER_SESSION_WAIT_MS)
				: false;
		}
		const epoch = getAuthVerificationEpoch();

		const owns = () => getAuthVerificationEpoch() === epoch && !get(auth).token && !get(logoutInProgress);
		return await withRefreshLock(async () => {
			if (!owns()) return !!get(auth).token;
			const res = await postRefresh();
			if (!owns()) return !!get(auth).token;
			if (!res.ok) {
				if (res.status === 401 || res.status === 403 || res.status === 404) {
					// A peer may have been throttled or suspended during the first request.
					if (await requestSharedAuth(PEER_SESSION_WAIT_MS)) return true;
					clearSessionMarker();
				}
				return false;
			}
			const data = await res.json();
			if (!owns()) return !!get(auth).token;
			setLoginAuth(restoredAuthState(data));
			return true;
		});
	} catch {
		return !!get(auth).token;
	} finally {
		authRestoring.set(false);
	}
}

/** Refresh the current session through the shared, coalesced refresh flow. */
export async function refreshSession({ proactive = false }: { proactive?: boolean } = {}): Promise<string | null> {
	const token = await tryRefresh({ preflight: proactive });
	if (!token && get(auth).token && !_sessionRevocationInProgress && !get(logoutInProgress)) {
		await handleUnauthorized();
	}
	return token;
}

/** Protect the one-time result and drain any earlier refresh before the mutation. */
export function beginSecondFactorChange() {
	const release = holdSecondFactorResult();
	return { release, settled: (_refreshPromise ?? Promise.resolve(null)).catch(() => null) };
}

/**
 * Fence new refreshes while an explicit logout revokes the freshest token.
 * A refresh already running keeps its normal state transition, so callers can
 * await it and revoke the rotated access token without a mint-after-revoke gap.
 */
export function beginSessionRevocation(): Promise<string | null> {
	const pendingRefresh = _refreshPromise;
	_sessionRevocationInProgress = true;
	return pendingRefresh ?? Promise.resolve(null);
}

export function endSessionRevocation(): void {
	_sessionRevocationInProgress = false;
}

function auditPage(): string | undefined {
	if (!browser) return undefined;
	const path = window.location.pathname;
	if (!/^\/(?:dashboard|admin|account)(?:\/|$)/.test(path)) return undefined;
	return path.split('/').map((segment) =>
		segment.length > 32 || /^[0-9a-f]{8}-[0-9a-f-]{27,}$/i.test(segment) ? ':id' : segment
	).join('/').slice(0, 255);
}

function _buildHeaders(token?: string, projectId?: string, extra?: HeadersInit, method?: string): Record<string, string> {
	const headers: Record<string, string> = extra instanceof Headers
		? Object.fromEntries(extra.entries())
		: Array.isArray(extra) ? Object.fromEntries(extra) : { ...extra };
	for (const key of Object.keys(headers)) {
		if ((token && key.toLowerCase() === 'authorization') || (projectId && key.toLowerCase() === 'x-project-id')) {
			delete headers[key];
		}
	}
	if (token) {
		headers['Authorization'] = `Bearer ${token}`;
	}
	if (projectId) {
		headers['X-Project-Id'] = projectId;
	}
	if (token && method && !['GET', 'HEAD', 'OPTIONS'].includes(method.toUpperCase())) {
		const page = auditPage();
		if (page) headers['X-Afterglow-Page'] = page;
	}
	return headers;
}

interface AuthRequestOptions {
	suppressAuthRedirect?: boolean;
	allowDuringRevocation?: boolean;
	// Only the scope mutation may finish its preflight refresh while it owns the switch.
	allowDuringScopeChange?: boolean;
	// Accepted non-idempotent operations must not be repeated after a 401.
	replayOnUnauthorized?: boolean;
	signal?: AbortSignal | null;
}

function waitForRefresh<T>(refresh: Promise<T>, signal?: AbortSignal | null): Promise<T> {
	if (!signal) return refresh;
	signal.throwIfAborted();
	const { promise, resolve, reject } = Promise.withResolvers<T>();
	const abort = () => reject(signal.reason);
	signal.addEventListener('abort', abort, { once: true });
	refresh.then(
		(token) => { signal.removeEventListener('abort', abort); resolve(token); },
		(error) => { signal.removeEventListener('abort', abort); reject(error); },
	);
	return promise;
}

async function waitForScopeChange(signal?: AbortSignal | null): Promise<void> {
	if (!get(projectSwitching)) return;
	const { promise, resolve } = Promise.withResolvers<void>();
	const unsubscribe = projectSwitching.subscribe(switching => { if (!switching) resolve(); });
	try { await waitForRefresh(promise, signal); } finally { unsubscribe(); }
}

// Token → owning logical scope, so a caller holding a token rotated by refresh can still
// be recognized. Bounded: only recent rotations of live sessions matter.
const MAX_TOKEN_SCOPES = 32;
const tokenScopes = new Map<string, string>();

function rememberTokenScope(state: AuthState): string | null {
	if (!state.token) return null;
	const key = sessionScopeKey(state);
	tokenScopes.delete(state.token);
	tokenScopes.set(state.token, key);
	if (tokenScopes.size > MAX_TOKEN_SCOPES) {
		const oldest = tokenScopes.keys().next().value;
		if (oldest !== undefined) tokenScopes.delete(oldest);
	}
	return key;
}
auth.subscribe(rememberTokenScope);

function requestScopeKey(token: string): string | null {
	const live = get(auth);
	return live.token === token ? rememberTokenScope(live) : tokenScopes.get(token) ?? null;
}

function isLiveRequestScope(scopeKey: string | null): boolean {
	const live = get(auth);
	return scopeKey !== null && !!live.token && sessionScopeKey(live) === scopeKey;
}

async function withAuthRecovery<T extends { status: number }>(
	send: (token?: string) => Promise<T>,
	token: string | undefined,
	opts: AuthRequestOptions = {},
): Promise<T> {
	opts.signal?.throwIfAborted();
	// A request may be resent only under a rotated token of the same logical session,
	// user, domain and project; never under a later login or another project scope.
	const scopeKey = token ? requestScopeKey(token) : null;
	let requestToken = token;
	if (token && !_sessionRevocationInProgress && !get(secondFactorResultPending)) {
		const state = get(auth);
		// Background-tab timers can be suspended. The request itself owns this
		// check and waits for rotation before sending a soon-to-expire token.
		if (_refreshPromise || (
			state.token && state.accessExpiresAt
			&& state.accessExpiresAt <= Math.floor(Date.now() / 1000) + 120
		)) {
			const freshToken = await waitForRefresh(tryRefresh({ allowDuringScopeChange: opts.allowDuringScopeChange, preflight: true }), opts.signal);
			opts.signal?.throwIfAborted();
			// Ownership matters even when a later login reused the same token string.
			if (!isLiveRequestScope(scopeKey)) throw new ApiError(401, t('client.sessionExpired'));
			if (!freshToken) {
				if (!opts.suppressAuthRedirect && isLiveRequestScope(scopeKey)) void handleUnauthorized();
				throw new ApiError(401, t('client.sessionExpired'));
			}
			if (freshToken !== token) requestToken = freshToken;
		}
	}

	let response = await send(requestToken);
	opts.signal?.throwIfAborted();
	if (response.status === 401 && requestToken) {
		if (isLiveRequestScope(scopeKey) && get(projectSwitching) && !opts.allowDuringScopeChange) {
			// A scope commit may have consumed this JTI before its response was published.
			// Non-replay mutations wait too, but are never sent again.
			await waitForScopeChange(opts.signal);
			opts.signal?.throwIfAborted();
		}
		if (!isLiveRequestScope(scopeKey)) return response;
	}
	if (response.status === 401 && requestToken && opts.replayOnUnauthorized !== false) {
		const liveToken = get(auth).token;
		const retryToken = liveToken && liveToken !== requestToken
			? liveToken
			: await waitForRefresh(tryRefresh({ allowDuringRevocation: opts.allowDuringRevocation, allowDuringScopeChange: opts.allowDuringScopeChange }), opts.signal);
		opts.signal?.throwIfAborted();
		if (retryToken && retryToken !== requestToken && isLiveRequestScope(scopeKey)) {
			response = await send(retryToken);
			requestToken = retryToken;
		}
		opts.signal?.throwIfAborted();
	}
	// A retried send can also overlap a scope commit that retires its JTI.
	if (response.status === 401 && requestToken && isLiveRequestScope(scopeKey)
		&& get(projectSwitching) && !opts.allowDuringScopeChange) {
		await waitForScopeChange(opts.signal);
		opts.signal?.throwIfAborted();
	}
	// A stale request's rejection must never end a different, live session.
	if (response.status === 401 && !opts.suppressAuthRedirect
		&& (!requestToken || get(auth).token === requestToken) && (!token || isLiveRequestScope(scopeKey))) {
		void handleUnauthorized();
	}
	return response;
}

/** Tutorial-mode dispatch for direct fetch callers: synthetic JSON or a fail-closed 409, never the real API. */
async function tutorialFetchResponse(path: string, options: RequestInit, projectId?: string): Promise<Response> {
	const chat = maybeMockChatResponse(path, options);
	if (chat) return chat;
	let body: unknown = options.body;
	if (typeof options.body === 'string') {
		try { body = JSON.parse(options.body); } catch { /* keep the raw body */ }
	}
	const mock = await maybeMockJson<unknown>(options.method ?? 'GET', path, body, undefined, projectId);
	if (mock === symbolNoMatch) throw new ApiError(409, tt('mockup.unsupported'), 'mockup.unsupported');
	return new Response(JSON.stringify(mock ?? null), { status: 200, headers: { 'Content-Type': 'application/json' } });
}

/** First-party HTTP handshake recovery; callers retain response/body ownership. */
export function fetchWithAuth(
	path: string,
	options: RequestInit = {},
	token?: string,
	projectId?: string,
	reqOpts?: { suppressAuthRedirect?: boolean; baseUrl?: string; replayOnUnauthorized?: boolean; beforeDispatch?: () => void; experience?: ExperienceContext; onExperienceDispatch?: (ctx: ExperienceContext) => void },
): Promise<Response> {
	const baseUrl = reqOpts?.baseUrl ?? getBaseUrl();
	// A stale caller token must not inherit the later login's passive browser owner.
	const observed = !token || isLiveRequestScope(requestScopeKey(token))
		? reqOpts?.experience ?? beginExperienceRequest(options.method, new Headers(options.headers).get('Accept') === 'text/event-stream' ? 'shared.stream' : 'page')
		: undefined;
	let attempt = 0;
	return withAuthRecovery(
		async (currentToken) => {
			// Preflight token rotation may outlive a caller's editor or observation scope.
			reqOpts?.beforeDispatch?.();
			const span = experienceRequest(observed, ++attempt);
			if (span.context) reqOpts?.onExperienceDispatch?.(span.context);
			// Tutorial sessions never reach the real API: answer from synthetic state or fail closed.
			if (isMockAuthActive()) return tutorialFetchResponse(path, options, projectId);
			// A tutorial on real resources notes what the person's own requests create; it never sends one.
			const tourSettled = observeTourRequest(path, options.method, options.body);
			let response: Response;
			try {
				response = await fetch(`${baseUrl}${path}`, {
					...options,
					headers: { ..._buildHeaders(currentToken, projectId, options.headers, options.method), ...span.headers },
				});
			} catch (error) {
				tourSettled?.(null);
				throw error;
			}
			tourSettled?.(response);
			if (span.context) recordExperience(span.context, 'result.received', { ...experienceRequestReference(response), stage: 'response' });
			return response;
		},
		token,
		{
			signal: options.signal,
			suppressAuthRedirect: reqOpts?.suppressAuthRedirect,
			replayOnUnauthorized: reqOpts?.replayOnUnauthorized,
			allowDuringRevocation: path === '/api/v1/auth/logout' || path === '/api/v1/auth/logout-all',
			allowDuringScopeChange: options.method === 'POST' && ['/api/v1/auth/token/domain', '/api/v1/auth/token/workspace', '/api/v1/auth/token/project'].includes(path),
		},
	);
}

let logicalReadEpoch = 0;
let logicalReadOwner = '';
auth.subscribe((state) => {
	const owner = JSON.stringify([!!state.token, sessionScopeKey(state), state.isSystemAdmin,
		state.isDomainManager, state.canWrite, (state.roles ?? []).toSorted()]);
	if (owner !== logicalReadOwner) {
		logicalReadOwner = owner;
		logicalReadEpoch += 1;
	}
});

async function request<T>(
	path: string,
	options: RequestInit = {},
	token?: string,
	projectId?: string,
	// Fix 3: caller가 401을 직접 처리하는 경우 전역 로그아웃 리다이렉트를 억제할 수 있음
	reqOpts?: { suppressAuthRedirect?: boolean; baseUrl?: string; replayOnUnauthorized?: boolean; beforeDispatch?: () => void; timeoutMs?: number; experience?: ExperienceContext; onExperienceDispatch?: (ctx: ExperienceContext) => void }
): Promise<T> {
	options.signal?.throwIfAborted();
	const method = (options.method ?? 'GET').toString().toUpperCase();
	const requestBaseUrl = reqOpts?.baseUrl ?? getBaseUrl();
	const readEpoch = logicalReadEpoch;
	const assertReadOwner = () => {
		if (method === 'GET' && token && readEpoch !== logicalReadEpoch) {
			throw new DOMException(t('client.operationAborted'), 'AbortError');
		}
	};
	let requestBody: unknown = options.body;
	if (typeof options.body === 'string') {
		try { requestBody = JSON.parse(options.body); } catch { /* non-JSON body */ }
	}
	const sentAt = Date.now();
	const accepted = (response: T): T => {
		if (method !== 'GET' && method !== 'HEAD') publishMutation({ method, path, body: requestBody, response, token, projectId, sentAt, answeredAt: Date.now() });
		return response;
	};
	reqOpts?.beforeDispatch?.();
	const mock = await maybeMockJson<T>(method, path, requestBody, token, projectId);
	options.signal?.throwIfAborted();
	assertReadOwner();
	if (mock !== symbolNoMatch) return accepted(mock);

	const res = await fetchWithAuth(path, {
		...options,
		headers: { 'Content-Type': 'application/json', ...options.headers },
		credentials: options.credentials ?? 'include',
		signal: options.signal ? AbortSignal.any([options.signal, AbortSignal.timeout(reqOpts?.timeoutMs ?? 30_000)]) : AbortSignal.timeout(reqOpts?.timeoutMs ?? 30_000),
	}, token, projectId, { ...reqOpts, baseUrl: requestBaseUrl });
	assertReadOwner();

	if (!res.ok) {
		let detail = res.statusText;
		let code: string | undefined;
		let linkTicket: { link_token: string; domain_id: string } | undefined;
		let entryTicket: ProviderEntryTicket | undefined;
		let signupTicket: ProviderSignupTicket | undefined;
		let secondFactorTickets: ReturnType<typeof decodeSecondFactorTickets> | undefined;
		let imagePricingNotReady: ImagePricingNotReady | undefined;
		let bookingQuota: ReturnType<typeof decodeBookingQuota>;
		try {
			const body = await res.json();
			detail = formatErrorDetail(body, res.statusText);
			({ code, linkTicket, entryTicket, signupTicket } = decodeProviderCallbackError(body));
			secondFactorTickets = decodeSecondFactorTickets(body, code);
			imagePricingNotReady = decodeImagePricingNotReady(body);
			if (res.status === 409) bookingQuota = decodeBookingQuota(body);
			if (!code && res.status === 403 && (body?.detail === 'signup_approval_pending' || body?.detail === 'signup_approval_rejected')) code = body.detail;
			// Never serialize a bearer ticket into an error message or alert, even if malformed.
			if (code?.startsWith('second_factor_') || code === 'account_link_required' || code === 'account_entry_required' || code === 'account_signup_required') detail = code;
		} catch {
			detail = await res.text().catch(() => res.statusText);
		}
		assertReadOwner();
		// Only the platform's explicit authority denial demotes the admin console; native
		// operation or domain-boundary 403s leave verified system-admin authority intact.
		if (res.status === 403 && code === 'system_admin_required' && /^\/api\/v1\/admin(?:\/|$|[?#])/.test(path)) {
			void handleAdminForbidden();
		}
		throw new ApiError(res.status, detail, code, linkTicket, entryTicket, imagePricingNotReady, signupTicket, secondFactorTickets, bookingQuota);
	}

	if (res.status === 204) return accepted(undefined as T);
	const data = await res.json();
	assertReadOwner();
	return accepted(data);
}

export interface PrefetchOptions {
	ttlMs?: number;
	signal?: AbortSignal;
	suppressAuthRedirect?: boolean;
	experience?: ExperienceContext;
}

export interface PrefetchInvalidation {
	token?: string;
	projectId?: string;
	path?: string;
}

interface RequestScope {
	baseUrl: string;
	token: string | undefined;
	projectId: string | undefined;
	mockProfile: MockupProfileId | null;
	mockRevision: number;
	epoch: number;
	key: string;
}

interface FamilyMetadata {
	scope: RequestScope;
	logicalUrl: string;
}

interface WarmEntry {
	snapshot: unknown;
	expiresAt: number;
}

export interface ApiReadOptions { refresh?: boolean; signal?: AbortSignal; suppressAuthRedirect?: boolean; cache?: RequestCache; replayOnUnauthorized?: boolean; timeoutMs?: number; experience?: ExperienceContext }
export interface ApiMutationOptions { signal?: AbortSignal; suppressAuthRedirect?: boolean; cache?: RequestCache; replayOnUnauthorized?: boolean; beforeDispatch?: () => void; timeoutMs?: number; experience?: ExperienceContext }
interface PhysicalObservation { spanId?: string; independent?: boolean; received?: boolean }
const speculativeObservations = new WeakMap<Promise<void>, PhysicalObservation>();
interface OrdinaryPending {
	raw: Promise<unknown>;
	physical?: PhysicalObservation;
	joined: boolean;
	valid: boolean;
	snapshotReady: boolean;
	snapshot: unknown;
	cloneFailed: boolean;
	retry: (physical?: PhysicalObservation) => Promise<unknown>;
}

const MAX_WARM_ENTRIES = 64;
const MAX_SPECULATIVE_LEADERS = 64;
const DEFAULT_PREFETCH_TTL_MS = 30_000;

const warmEntries = browser ? new Map<string, WarmEntry>() : null;
const ordinaryPending = browser ? new Map<string, OrdinaryPending>() : null;
const forcedPending = browser ? new Map<string, OrdinaryPending>() : null;
const sharedSpeculativePending = browser ? new Map<string, Promise<void>>() : null;
const activeSpeculativeLeaders = browser ? new Set<Promise<void>>() : null;
const familyEpochs = browser ? new Map<string, number>() : null;
const familyMetadata = browser ? new Map<string, FamilyMetadata>() : null;
const familyActiveCounts = browser ? new Map<string, number>() : null;

function captureRequestScope(token?: string, projectId?: string): RequestScope {
	const baseUrl = getBaseUrl();
	const mockProfile = getActiveMockupProfile();
	const mockRevision = getMockupRevision();
	return {
		baseUrl,
		token,
		projectId,
		mockProfile,
		mockRevision,
		epoch: logicalReadEpoch,
		key: JSON.stringify([baseUrl, token ?? null, projectId ?? null, mockProfile, mockRevision, logicalReadEpoch]),
	};
}

function normalizeGetPath(
	path: string,
	scope: RequestScope,
	forceRefresh = false,
): { logicalUrl: string; requestPath: string; refresh: boolean } {
	const url = new URL(path, `${scope.baseUrl}/`);
	const refresh = forceRefresh || url.searchParams.getAll('refresh').includes('true');
	url.searchParams.delete('cache');
	url.searchParams.delete('refresh');
	const logicalQuery = url.searchParams.toString();
	const logicalUrl = `${url.origin}${url.pathname}${logicalQuery ? `?${logicalQuery}` : ''}`;
	url.searchParams.append(refresh ? 'refresh' : 'cache', 'true');
	return {
		logicalUrl,
		requestPath: `${url.pathname}${url.search}`,
		refresh,
	};
}

function registerFamily(scope: RequestScope, logicalUrl: string): string {
	const familyKey = JSON.stringify([scope.key, logicalUrl]);
	familyMetadata?.set(familyKey, { scope, logicalUrl });
	return familyKey;
}

function advanceFamilyEpoch(familyKey: string): number {
	if (!familyEpochs) return 0;
	const next = (familyEpochs.get(familyKey) ?? 0) + 1;
	familyEpochs.set(familyKey, next);
	return next;
}

function pruneFamily(familyKey: string): void {
	if ((familyActiveCounts?.get(familyKey) ?? 0) > 0 || warmEntries?.has(familyKey)) return;
	familyActiveCounts?.delete(familyKey);
	familyEpochs?.delete(familyKey);
	familyMetadata?.delete(familyKey);
}

function retainFamily(familyKey: string): void {
	if (!familyActiveCounts) return;
	familyActiveCounts.set(familyKey, (familyActiveCounts.get(familyKey) ?? 0) + 1);
}

function releaseFamily(familyKey: string): void {
	if (!familyActiveCounts) return;
	const remaining = (familyActiveCounts.get(familyKey) ?? 1) - 1;
	if (remaining > 0) familyActiveCounts.set(familyKey, remaining);
	else familyActiveCounts.delete(familyKey);
	pruneFamily(familyKey);
}

function trackFamilyDispatch<T>(familyKey: string, promise: Promise<T>): Promise<T> {
	retainFamily(familyKey);
	return promise.finally(() => releaseFamily(familyKey));
}

function detachFamilyReads(familyKey: string): void {
	for (const suppressAuthRedirect of [false, true]) {
		const key = JSON.stringify([familyKey, suppressAuthRedirect]);
		for (const pending of [ordinaryPending?.get(key), forcedPending?.get(key)]) {
			if (pending) pending.valid = false;
		}
		ordinaryPending?.delete(key);
		forcedPending?.delete(key);
	}
}

function invalidateExactScope(scope: RequestScope, retirePending = true): void {
	if (!familyMetadata) return;
	for (const [familyKey, metadata] of familyMetadata) {
		if (metadata.scope.key !== scope.key) continue;
		warmEntries?.delete(familyKey);
		if (retirePending) detachFamilyReads(familyKey);
		advanceFamilyEpoch(familyKey);
		pruneFamily(familyKey);
	}
}

export function clearPrefetchCache(opts: PrefetchInvalidation = {}): void {
	if (!familyMetadata) return;
	const hasToken = Object.prototype.hasOwnProperty.call(opts, 'token');
	const hasProject = Object.prototype.hasOwnProperty.call(opts, 'projectId');
	const pathLogicalUrl = opts.path
		? normalizeGetPath(opts.path, captureRequestScope(), false).logicalUrl
		: null;
	for (const [familyKey, metadata] of familyMetadata) {
		if (hasToken && metadata.scope.token !== opts.token) continue;
		if (hasProject && metadata.scope.projectId !== opts.projectId) continue;
		if (pathLogicalUrl !== null && metadata.logicalUrl !== pathLogicalUrl) continue;
		warmEntries?.delete(familyKey);
		detachFamilyReads(familyKey);
		advanceFamilyEpoch(familyKey);
		pruneFamily(familyKey);
	}
}

function validWarmEntry(familyKey: string): WarmEntry | null {
	const entry = warmEntries?.get(familyKey);
	if (!entry) return null;
	if (entry.expiresAt <= Date.now()) {
		warmEntries?.delete(familyKey);
		return null;
	}
	warmEntries?.delete(familyKey);
	warmEntries?.set(familyKey, entry);
	return entry;
}

function publishWarmEntry(familyKey: string, snapshot: unknown, expiresAt: number): void {
	if (!warmEntries) return;
	warmEntries.delete(familyKey);
	warmEntries.set(familyKey, { snapshot, expiresAt });
	while (warmEntries.size > MAX_WARM_ENTRIES) {
		const oldestKey = warmEntries.keys().next().value as string | undefined;
		if (oldestKey === undefined) break;
		warmEntries.delete(oldestKey);
		pruneFamily(oldestKey);
	}
}

function dispatchJsonGet<T>(
	requestPath: string,
	baseUrl: string,
	token: string | undefined,
	projectId: string | undefined,
	signal: AbortSignal | undefined,
	suppressAuthRedirect: boolean,
	experience?: ExperienceContext,
	physical?: PhysicalObservation,
): Promise<T> {
	return request<T>(
		requestPath,
		{ method: 'GET', signal },
		token,
		projectId,
		{ suppressAuthRedirect, baseUrl, experience, onExperienceDispatch: ctx => { if (physical) physical.spanId = ctx.spanId; } },
	);
}

/** A consumer can observe a shared/cache result without claiming its own network dispatch. */
function observeRead<T>(experience: ExperienceContext | undefined, pending: Promise<T>, transport: 'network' | 'cache' | 'shared', physical?: PhysicalObservation): Promise<T> {
	if (!experience) return pending;
	return pending.then(value => {
		recordExperience(experience, 'result.received', { transport: physical?.independent ? 'network' : transport, stage: 'response', ...(physical?.spanId ? { physical_span_id: physical.spanId } : {}) });
		return value;
	}, error => {
		// A decoded HTTP failure was received too; link it without treating a
		// network rejection or an aborted consumer as a received response.
		if (error instanceof ApiError && physical?.spanId) {
			recordExperience(experience, 'result.received', { transport: physical.independent ? 'network' : transport, stage: 'response', http_status: error.status, physical_span_id: physical.spanId });
		}
		throw error;
	});
}

function dispatchIndependentOrdinary<T>(
	familyKey: string,
	requestPath: string,
	baseUrl: string,
	token: string | undefined,
	projectId: string | undefined,
	suppressAuthRedirect: boolean,
	physical?: PhysicalObservation,
): Promise<T> {
	advanceFamilyEpoch(familyKey);
	if (physical) physical.independent = true;
	return trackFamilyDispatch(
		familyKey,
		dispatchJsonGet<T>(requestPath, baseUrl, token, projectId, undefined, suppressAuthRedirect, undefined, physical),
	);
}

async function resolveOrdinaryLeader<T>(entry: OrdinaryPending): Promise<T> {
	const value = await entry.raw as T;
	if (!entry.valid) throw new DOMException(t('client.operationAborted'), 'AbortError');
	if (!entry.joined) return value;
	try {
		if (!entry.snapshotReady) {
			entry.snapshot = structuredClone(value);
			entry.snapshotReady = true;
		}
		return structuredClone(entry.snapshot) as T;
	} catch {
		entry.cloneFailed = true;
		return value;
	}
}

async function resolveOrdinaryWaiter<T>(entry: OrdinaryPending, physical?: PhysicalObservation): Promise<T> {
	let value: unknown;
	try {
		value = await entry.raw;
	} catch (error) {
		if (physical) physical.spanId = entry.physical?.spanId;
		throw error;
	}
	if (!entry.valid) throw new DOMException(t('client.operationAborted'), 'AbortError');
	try {
		if (entry.cloneFailed) throw new DOMException('Result is not cloneable', 'DataCloneError');
		if (!entry.snapshotReady) {
			entry.snapshot = structuredClone(value);
			entry.snapshotReady = true;
		}
		const snapshot = structuredClone(entry.snapshot) as T;
		if (physical) physical.spanId = entry.physical?.spanId;
		return snapshot;
	} catch {
		return entry.retry(physical) as Promise<T>;
	}
}

function getOrdinary<T>(
	familyKey: string,
	requestPath: string,
	baseUrl: string,
	token: string | undefined,
	projectId: string | undefined,
	signal: AbortSignal | undefined,
	suppressAuthRedirect: boolean,
	experience?: ExperienceContext,
): Promise<T> {
	if (signal?.aborted) {
		return Promise.reject(new DOMException(t('client.operationAborted'), 'AbortError'));
	}

	const pendingKey = JSON.stringify([familyKey, suppressAuthRedirect]);
	const forced = forcedPending?.get(pendingKey);
	if (forced) {
		forced.joined = true;
		const physical: PhysicalObservation = {};
		return observeRead(experience, waitForRefresh(resolveOrdinaryWaiter<T>(forced, physical), signal), 'shared', physical);
	}

	if (browser) {
		const warm = validWarmEntry(familyKey);
		if (warm) {
			try {
				return observeRead(experience, Promise.resolve(structuredClone(warm.snapshot) as T), 'cache');
			} catch {
				warmEntries?.delete(familyKey);
			}
		}
	}

	if (!browser) {
		advanceFamilyEpoch(familyKey);
		return trackFamilyDispatch(
			familyKey,
			dispatchJsonGet<T>(requestPath, baseUrl, token, projectId, signal, suppressAuthRedirect),
		);
	}

	const pending = ordinaryPending?.get(pendingKey);
	if (pending) {
		pending.joined = true;
		const physical: PhysicalObservation = {};
		return observeRead(experience, waitForRefresh(resolveOrdinaryWaiter<T>(pending, physical), signal), 'shared', physical);
	}
	const retryMetadata = familyMetadata?.get(familyKey);

	advanceFamilyEpoch(familyKey);
	const physical: PhysicalObservation = {};
	const entry: OrdinaryPending = {
		raw: trackFamilyDispatch(
			familyKey,
			dispatchJsonGet<unknown>(requestPath, baseUrl, token, projectId, undefined, suppressAuthRedirect, undefined, physical),
		),
		joined: false,
		physical,
		valid: true,
		snapshotReady: false,
		snapshot: undefined,
		cloneFailed: false,
		retry: (retryPhysical) => {
			if (retryMetadata) familyMetadata?.set(familyKey, retryMetadata);
			return dispatchIndependentOrdinary(
				familyKey,
				requestPath,
				baseUrl,
				token,
				projectId,
				suppressAuthRedirect, retryPhysical,
			);
		},
	};
	ordinaryPending?.set(pendingKey, entry);
	void entry.raw.finally(() => {
		if (ordinaryPending?.get(pendingKey) === entry) ordinaryPending.delete(pendingKey);
	}).catch(() => undefined);
	return observeRead(experience, waitForRefresh(resolveOrdinaryLeader<T>(entry), signal), 'network', physical);
}

function getForced<T>(
	familyKey: string,
	requestPath: string,
	baseUrl: string,
	token: string | undefined,
	projectId: string | undefined,
	signal: AbortSignal | undefined,
	suppressAuthRedirect: boolean,
	experience?: ExperienceContext,
): Promise<T> {
	if (!browser) return dispatchJsonGet<T>(requestPath, baseUrl, token, projectId, signal, suppressAuthRedirect);
	const pendingKey = JSON.stringify([familyKey, suppressAuthRedirect]);
	const pending = forcedPending?.get(pendingKey);
	if (pending) {
		pending.joined = true;
		const physical: PhysicalObservation = {};
		return observeRead(experience, waitForRefresh(resolveOrdinaryWaiter<T>(pending, physical), signal), 'shared', physical);
	}
	const previous = ordinaryPending?.get(pendingKey)?.raw;
	const epoch = logicalReadEpoch;
	warmEntries?.delete(familyKey);
	advanceFamilyEpoch(familyKey);
	const physical: PhysicalObservation = {};
	const raw = trackFamilyDispatch(familyKey, (async () => {
		if (previous) await previous.catch(() => undefined);
		if (epoch !== logicalReadEpoch) throw new DOMException(t('client.operationAborted'), 'AbortError');
		return dispatchJsonGet<unknown>(requestPath, baseUrl, token, projectId, undefined, suppressAuthRedirect, undefined, physical);
	})());
	const entry: OrdinaryPending = {
		raw, joined: false, valid: true, snapshotReady: false, snapshot: undefined, cloneFailed: false,
		physical,
		retry: (retryPhysical) => dispatchIndependentOrdinary(familyKey, requestPath, baseUrl, token, projectId, suppressAuthRedirect, retryPhysical),
	};
	forcedPending?.set(pendingKey, entry);
	void raw.finally(() => {
		if (forcedPending?.get(pendingKey) === entry) forcedPending.delete(pendingKey);
	}).catch(() => undefined);
	return observeRead(experience, waitForRefresh(resolveOrdinaryLeader<T>(entry), signal), 'network', physical);
}

async function prefetchJson<T>(
	path: string,
	token?: string,
	projectId?: string,
	opts: PrefetchOptions = {},
): Promise<void> {
	if (!browser || opts.signal?.aborted) return;
	const scope = captureRequestScope(token, projectId);
	const normalized = normalizeGetPath(path, scope, false);
	if (normalized.refresh) return;
	const familyKey = registerFamily(scope, normalized.logicalUrl);
	if (validWarmEntry(familyKey)) {
		recordExperience(opts.experience, 'result.received', { transport: 'cache', stage: 'response' });
		return;
	}

	const ttlMs = opts.ttlMs === undefined || !Number.isFinite(opts.ttlMs)
		? DEFAULT_PREFETCH_TTL_MS
		: Math.max(0, opts.ttlMs);
	const suppressAuthRedirect = opts.suppressAuthRedirect ?? true;
	const canShare = !opts.signal && ttlMs > 0;
	const pendingKey = canShare
		? JSON.stringify([familyKey, suppressAuthRedirect, ttlMs])
		: null;
	if (pendingKey) {
		const pending = sharedSpeculativePending?.get(pendingKey);
		if (pending) return pending.then(() => {
			const physical = speculativeObservations.get(pending);
			if (physical?.received) recordExperience(opts.experience, 'result.received', { transport: 'shared', stage: 'response', ...(physical.spanId ? { physical_span_id: physical.spanId } : {}) });
		});
	}
	if ((activeSpeculativeLeaders?.size ?? 0) >= MAX_SPECULATIVE_LEADERS) {
		pruneFamily(familyKey);
		return;
	}

	const publicationEpoch = advanceFamilyEpoch(familyKey);
	retainFamily(familyKey);
	let leader!: Promise<void>;
	const physical: PhysicalObservation = {};
	leader = dispatchJsonGet<T>(
		normalized.requestPath,
		scope.baseUrl,
		token,
		projectId,
		opts.signal,
		suppressAuthRedirect, undefined, physical,
	).then((value) => {
		physical.received = true;
		if (opts.signal?.aborted || ttlMs === 0 || familyEpochs?.get(familyKey) !== publicationEpoch) return;
		try {
			publishWarmEntry(familyKey, structuredClone(value), Date.now() + ttlMs);
		} catch {
			// Speculative values that cannot be isolated are not reusable.
		}
	}).catch(() => {
		// Speculation never redirects by default and never surfaces failures.
	}).finally(() => {
		activeSpeculativeLeaders?.delete(leader);
		if (pendingKey && sharedSpeculativePending?.get(pendingKey) === leader) {
			sharedSpeculativePending.delete(pendingKey);
		}
		releaseFamily(familyKey);
	});
	activeSpeculativeLeaders?.add(leader);
	speculativeObservations.set(leader, physical);
	if (pendingKey) sharedSpeculativePending?.set(pendingKey, leader);
	if (!opts.experience) return leader;
	return leader.then(() => {
		if (physical.received) recordExperience(opts.experience, 'result.received', { transport: 'network', stage: 'response', ...(physical.spanId ? { physical_span_id: physical.spanId } : {}) });
	});
}

/** A section of a bundled read: its route's own body on success, otherwise only that route's status. */
interface BundleSection { status: number; body?: unknown }

/**
 * One authenticated read that stands in for several ordinary GETs (`sections` maps the bundle's
 * section names to the paths they replace). While the bundle is in flight each section path is
 * pending, so ordinary `get` calls join it instead of sending their own request. Only sections
 * named in `warm` also stay cached for `ttlMs` after it settles: a section that changes through
 * requests outside the `api` mutation helpers (chat runs, usage) must be read fresh afterwards.
 * A section the bundle did not return with 200, or a failed bundle, is read on its own path, so
 * every caller still sees that route's own result or error.
 */
function prefetchBundle(
	path: string,
	token: string | undefined,
	projectId: string | undefined,
	sections: Readonly<Record<string, string>>,
	opts: { warm?: readonly string[]; ttlMs?: number } = {},
): void {
	if (!browser || !ordinaryPending) return;
	const scope = captureRequestScope(token, projectId);
	const warmMs = opts.ttlMs ?? DEFAULT_PREFETCH_TTL_MS;
	const targets: { name: string; requestPath: string; familyKey: string; pendingKey: string }[] = [];
	for (const [name, sectionPath] of Object.entries(sections)) {
		const normalized = normalizeGetPath(sectionPath, scope, false);
		if (normalized.refresh) continue;
		const familyKey = registerFamily(scope, normalized.logicalUrl);
		const pendingKey = JSON.stringify([familyKey, false]);
		if (validWarmEntry(familyKey) || ordinaryPending.has(pendingKey) || forcedPending?.has(pendingKey)) continue;
		targets.push({ name, requestPath: normalized.requestPath, familyKey, pendingKey });
	}
	if (!targets.length) return;
	const bundle = dispatchJsonGet<Record<string, BundleSection>>(
		normalizeGetPath(path, scope, false).requestPath, scope.baseUrl, token, projectId, undefined, true,
	).catch(() => null);
	for (const target of targets) {
		const epoch = advanceFamilyEpoch(target.familyKey);
		const physical: PhysicalObservation = {};
		const raw = trackFamilyDispatch(target.familyKey, bundle.then((value) => {
			const section = value?.[target.name];
			if (section?.status !== 200 || !('body' in section)) {
				// The route's own request: its own status, error body and auth redirect.
				return dispatchJsonGet<unknown>(target.requestPath, scope.baseUrl, token, projectId, undefined, false, undefined, physical);
			}
			if (opts.warm?.includes(target.name) && warmMs > 0 && familyEpochs?.get(target.familyKey) === epoch) {
				try {
					publishWarmEntry(target.familyKey, structuredClone(section.body), Date.now() + warmMs);
				} catch {
					// A value that cannot be isolated is still returned to the pending callers.
				}
			}
			return section.body;
		}));
		const entry: OrdinaryPending = {
			raw, joined: false, valid: true, snapshotReady: false, snapshot: undefined, cloneFailed: false,
			physical,
			retry: (retryPhysical) => dispatchIndependentOrdinary(target.familyKey, target.requestPath, scope.baseUrl, token, projectId, false, retryPhysical),
		};
		ordinaryPending.set(target.pendingKey, entry);
		void raw.finally(() => {
			if (ordinaryPending?.get(target.pendingKey) === entry) ordinaryPending.delete(target.pendingKey);
		}).catch(() => undefined);
	}
}

export function beginMutationCacheFence(
	token?: string,
	projectId?: string,
): { baseUrl: string; finish: () => void } {
	const scope = captureRequestScope(token, projectId);
	invalidateExactScope(scope);
	return {
		baseUrl: scope.baseUrl,
		finish: () => invalidateExactScope(scope),
	};
}

async function withMutationInvalidation<T>(
	scope: RequestScope,
	mutation: () => Promise<T>,
): Promise<T> {
	invalidateExactScope(scope);
	try {
		return await mutation();
	} finally {
		invalidateExactScope(scope);
	}
}

function uploadWithAuthProgress<T>(
	method: 'POST' | 'PUT',
	path: string,
	body: FormData | Blob,
	onProgress: (event: { loaded: number; total: number }) => void,
	token?: string,
	projectId?: string,
	contentType?: string,
	experience?: ExperienceContext,
): { promise: Promise<T>; abort: () => void } {
	const scope = captureRequestScope(token, projectId);
	invalidateExactScope(scope);
	const controller = new AbortController();
	let activeXhr: XMLHttpRequest | undefined;
	const observed = !token || isLiveRequestScope(requestScopeKey(token)) ? experience ?? beginExperienceRequest(method) : undefined;
	let attempt = 0;
	const promise = withAuthRecovery(
		(currentToken) => new Promise<XMLHttpRequest>((resolve, reject) => {
			const xhr = new XMLHttpRequest();
			activeXhr = xhr;
			xhr.open(method, `${scope.baseUrl}${path}`);
			const span = experienceRequest(observed, ++attempt);
			const headers = { ..._buildHeaders(currentToken, projectId, undefined, method), ...span.headers };
			if (contentType) headers['Content-Type'] = contentType;
			for (const [key, value] of Object.entries(headers)) xhr.setRequestHeader(key, value);
			xhr.timeout = 0;
			xhr.upload.onprogress = (event) => {
				if (event.lengthComputable) onProgress({ loaded: event.loaded, total: event.total });
			};
			xhr.onload = () => {
				if (span.context) {
					const requestId = xhr.getResponseHeader('X-Request-Id');
					recordExperience(span.context, 'result.received', { http_status: xhr.status, transport: 'network', stage: 'response', ...(requestId && /^req-[a-f0-9]{32}$/.test(requestId) ? { request_id: requestId } : {}) });
				}
				resolve(xhr);
			};
			xhr.onerror = () => reject(new Error(t('client.networkError')));
			xhr.onabort = () => reject(new ApiError(0, t('client.uploadCanceled')));
			xhr.send(body);
		}),
		token,
		{ signal: controller.signal },
	).then((xhr) => {
		if (xhr.status < 200 || xhr.status >= 300) {
			let detail = xhr.statusText;
			try { detail = JSON.parse(xhr.responseText)?.detail || detail; } catch { /* empty */ }
			throw new ApiError(xhr.status, detail);
		}
		if (xhr.status === 204) return undefined as T;
		try { return JSON.parse(xhr.responseText) as T; }
		catch { return undefined as T; }
	}).finally(() => invalidateExactScope(scope));
	return {
		promise,
		abort: () => {
			controller.abort(new ApiError(0, t('client.uploadCanceled')));
			activeXhr?.abort();
		},
	};
}

if (browser) {
	let observedScope: RequestScope | null = null;
	let observedToken: string | undefined;
	let observedProjectId: string | undefined;
	const syncObservedScope = () => {
		const next = captureRequestScope(observedToken, observedProjectId);
		if (observedScope && observedScope.key !== next.key) {
			const sameSessionRotation = observedScope.epoch === next.epoch
				&& observedScope.baseUrl === next.baseUrl && observedScope.projectId === next.projectId
				&& observedScope.mockProfile === next.mockProfile && observedScope.mockRevision === next.mockRevision;
			invalidateExactScope(observedScope, !sameSessionRotation);
		}
		observedScope = next;
	};
	auth.subscribe((state) => {
		observedToken = state.token ?? undefined;
		observedProjectId = state.projectId ?? undefined;
		syncObservedScope();
	});
	siteConfig.subscribe(syncObservedScope);
	onMockupRevisionChange(syncObservedScope);
}

export const api = {
	withExperience: bindExperienceApi,
	get: <T>(
		path: string,
		token?: string,
		projectId?: string,
		opts?: ApiReadOptions
	): Promise<T> => {
		if (opts?.signal?.aborted) {
			return Promise.reject(new DOMException(t('client.operationAborted'), 'AbortError'));
		}
		const scope = captureRequestScope(token, projectId);
		const publish = (pending: Promise<T>) => pending.then(value => {
			if ((scope.token || scope.mockProfile) && (scope.epoch !== logicalReadEpoch
				|| scope.baseUrl !== getBaseUrl() || scope.mockRevision !== getMockupRevision())) {
				throw new DOMException(t('client.operationAborted'), 'AbortError');
			}
			publishRead(value);
			return value;
		});
		// Consuming reads and explicit deadlines own their transport; a shared
		// default-budget flight must not shorten a longer preview's deadline.
		if (opts?.cache === 'no-store' || opts?.timeoutMs !== undefined) {
			const requestPath = opts.cache === 'no-store' ? path : normalizeGetPath(path, scope, opts.refresh).requestPath;
			return publish(request<T>(requestPath, { method: 'GET', signal: opts.signal, cache: 'no-store' }, token, projectId, {
				baseUrl: scope.baseUrl, suppressAuthRedirect: opts.suppressAuthRedirect, replayOnUnauthorized: opts.cache === 'no-store' ? opts.replayOnUnauthorized ?? false : opts.replayOnUnauthorized, timeoutMs: opts.timeoutMs, experience: opts.experience,
			}));
		}
		const normalized = normalizeGetPath(path, scope, opts?.refresh);
		const familyKey = registerFamily(scope, normalized.logicalUrl);
		const suppressAuthRedirect = opts?.suppressAuthRedirect ?? false;
		if (normalized.refresh) {
			return publish(getForced<T>(familyKey, normalized.requestPath, scope.baseUrl,
				token, projectId, opts?.signal, suppressAuthRedirect, opts?.experience));
		}
		return publish(getOrdinary<T>(
			familyKey,
			normalized.requestPath,
			scope.baseUrl,
			token,
			projectId,
			opts?.signal,
			suppressAuthRedirect, opts?.experience,
		));
	},
	prefetch: prefetchJson,
	prefetchBundle,
	clearPrefetchCache,
	post: <T>(path: string, body: unknown, token?: string, projectId?: string, opts?: ApiMutationOptions & { idempotencyKey?: string }) => {
		const scope = captureRequestScope(token, projectId);
		return withMutationInvalidation(scope, () =>
			request<T>(path, {
				method: 'POST', body: JSON.stringify(body), signal: opts?.signal, cache: opts?.cache,
				headers: opts?.idempotencyKey === undefined ? undefined : { 'Idempotency-Key': opts.idempotencyKey },
			}, token, projectId, { ...opts, baseUrl: scope.baseUrl })
		);
	},
	put: <T>(path: string, body: unknown, token?: string, projectId?: string, opts?: ApiMutationOptions) => {
		const scope = captureRequestScope(token, projectId);
		return withMutationInvalidation(scope, () =>
			request<T>(path, { method: 'PUT', body: JSON.stringify(body), signal: opts?.signal, cache: opts?.cache }, token, projectId, { ...opts, baseUrl: scope.baseUrl })
		);
	},
	putBlob: <T>(path: string, body: Blob, token?: string, projectId?: string, opts?: ApiMutationOptions) => {
		const scope = captureRequestScope(token, projectId);
		return withMutationInvalidation(scope, () =>
			request<T>(path, { method: 'PUT', body, headers: { 'Content-Type': body.type || 'application/octet-stream' }, signal: opts?.signal, cache: 'no-store' }, token, projectId, { ...opts, baseUrl: scope.baseUrl })
		);
	},
	patch: <T>(path: string, body: unknown, token?: string, projectId?: string, opts?: ApiMutationOptions) => {
		const scope = captureRequestScope(token, projectId);
		return withMutationInvalidation(scope, () =>
			request<T>(path, { method: 'PATCH', body: JSON.stringify(body), signal: opts?.signal, cache: opts?.cache }, token, projectId, { ...opts, baseUrl: scope.baseUrl })
		);
	},
	delete: <T>(path: string, token?: string, projectId?: string, opts?: ApiMutationOptions & { jsonBody?: unknown }) => {
		const scope = captureRequestScope(token, projectId);
		return withMutationInvalidation(scope, () =>
			request<T>(path, { method: 'DELETE', body: opts?.jsonBody === undefined ? undefined : JSON.stringify(opts.jsonBody), signal: opts?.signal, cache: opts?.cache }, token, projectId, { ...opts, baseUrl: scope.baseUrl })
		);
	},

	upload: <T>(path: string, formData: FormData, token?: string, projectId?: string, opts?: { experience?: ExperienceContext; replayOnUnauthorized?: boolean }): Promise<T> => {
		const scope = captureRequestScope(token, projectId);
		return withMutationInvalidation(scope, async () => {
			const res = await fetchWithAuth(path, {
				method: 'POST',
				body: formData,
				signal: AbortSignal.timeout(300_000),
			}, token, projectId, { ...opts, baseUrl: scope.baseUrl });
			if (!res.ok) {
				let detail = res.statusText;
				try {
					const body = await res.json();
					detail = formatErrorDetail(body, res.statusText);
				} catch {
					detail = await res.text().catch(() => res.statusText);
				}
				throw new ApiError(res.status, detail);
			}
			if (res.status === 204) return undefined as T;
			return res.json();
		});
	},

	uploadWithProgress: <T>(
		path: string,
		formData: FormData,
		onProgress: (event: { loaded: number; total: number }) => void,
		token?: string,
		projectId?: string,
		opts?: { experience?: ExperienceContext },
	): { promise: Promise<T>; abort: () => void } =>
		uploadWithAuthProgress<T>('POST', path, formData, onProgress, token, projectId, undefined, opts?.experience),

	putWithProgress: <T>(
		path: string,
		blob: Blob,
		contentType: string,
		onProgress: (event: { loaded: number; total: number }) => void,
		token?: string,
		projectId?: string,
		opts?: { experience?: ExperienceContext },
	): { promise: Promise<T>; abort: () => void } =>
		uploadWithAuthProgress<T>('PUT', path, blob, onProgress, token, projectId, contentType || 'application/octet-stream', opts?.experience),

	/** 절대 URL에 PUT (RGW presigned 등). 인증 헤더·Content-Type 미부착, ETag 반환.
	 * presigned upload_part는 X-Amz-SignedHeaders=host 만 서명하므로 Content-Type을 보내면
	 * RGW가 서명 불일치로 403을 반환할 수 있다. 호출자는 MIME 타입 없는 Blob을 전달해야 한다. */
	putAbsoluteWithProgress(
		url: string,
		body: Blob,
		onProgress: (p: { loaded: number; total: number }) => void,
		signal?: AbortSignal,
	): Promise<{ etag: string }> {
		const currentAuth = get(auth);
		const scope = captureRequestScope(
			currentAuth.token ?? undefined,
			currentAuth.projectId ?? undefined,
		);
		invalidateExactScope(scope);
		return new Promise<{ etag: string }>((resolve, reject) => {
			const xhr = new XMLHttpRequest();
			xhr.open('PUT', url, true);
			xhr.upload.onprogress = (e) => {
				if (e.lengthComputable) onProgress({ loaded: e.loaded, total: e.total });
			};
			xhr.onload = () => {
				if (xhr.status >= 200 && xhr.status < 300) {
					resolve({ etag: xhr.getResponseHeader('ETag') || '' });
				} else {
					const body = xhr.responseText?.slice(0, 400) || '';
					console.error('[S3 PUT] HTTP error', { status: xhr.status, body });
					reject(new ApiError(xhr.status, t('client.putFailed', { status: xhr.status })));
				}
			};
			xhr.onerror = () => {
				console.error('[S3 PUT] onerror (network failure)', {
					status: xhr.status,
					readyState: xhr.readyState,
					url: url.split('?')[0],
				});
				reject(new ApiError(0, t('client.networkError')));
			};
			xhr.onabort = () => reject(new ApiError(0, t('client.uploadCanceled')));
			signal?.addEventListener('abort', () => xhr.abort());
			xhr.send(body);
		}).finally(() => invalidateExactScope(scope));
	},

	downloadBlob: async (path: string, token?: string, projectId?: string, opts?: { experience?: ExperienceContext }): Promise<{ blob: Blob; filename: string }> => {
		const mock = await maybeMockBlob('GET', path, token, projectId);
		if (mock !== symbolNoMatch) return { blob: mock, filename: 'afterglow-mockup-kubeconfig.yaml' };
		const res = await fetchWithAuth(path, {
			method: 'GET',
			signal: AbortSignal.timeout(300_000),
		}, token, projectId, opts);
		if (!res.ok) {
			let detail = res.statusText;
			try { detail = (await res.json())?.detail || detail; } catch { /* empty */ }
			throw new ApiError(res.status, detail);
		}
		const disposition = res.headers.get('Content-Disposition') || '';
		const match = disposition.match(/filename="?([^"]+)"?/);
		const filename = match ? decodeURIComponent(match[1]) : 'download';
		const blob = await res.blob();
		return { blob, filename };
	},

	/**
	 * SSE (Server-Sent Events) 요청
	 * @param path API 경로
	 * @param body 요청 본문
	 * @param token 인증 토큰
	 * @param projectId 프로젝트 ID
	 * @param onMessage 각 메시지 수신 시 호출되는 콜백
	 * @param onError 에러 발생 시 호출되는 콜백
	 */
	postSse: <T>(
		path: string,
		body: unknown,
		token?: string,
		projectId?: string,
		onMessage?: (data: T) => void,
		onError?: (error: Error) => void,
		opts?: { experience?: ExperienceContext },
	): void => {
		const scope = captureRequestScope(token, projectId);
		invalidateExactScope(scope);
		const mockStream = maybeMockK3sStream(path, body, token, projectId);
		if (mockStream) {
			(async () => {
				try {
					for await (const message of mockStream) onMessage?.(message as T);
				} catch (err) {
					onError?.(err instanceof Error ? err : new Error(String(err)));
				}
				finally {
					invalidateExactScope(scope);
				}
			})();
			return;
		}

		// fetch로 POST 요청 후 스트림 처리
		fetchWithAuth(path, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json', 'Accept': 'text/event-stream' },
			body: JSON.stringify(body)
		}, token, projectId, { ...opts, baseUrl: scope.baseUrl }).then(async (response) => {
			if (!response.ok) {
				const text = await response.text();
				throw new ApiError(response.status, text || response.statusText);
			}

			const reader = response.body?.getReader();
			if (!reader) throw new Error(t('client.noResponseBody'));

			const decoder = new TextDecoder();
			let buffer = '';

			while (true) {
				const { done, value } = await reader.read();
				if (done) break;

				buffer += decoder.decode(value, { stream: true });
				const lines = buffer.split('\n');
				buffer = lines.pop() || '';

				for (const line of lines) {
					if (line.startsWith('data: ')) {
						try {
							const data = JSON.parse(line.slice(6)) as T;
							onMessage?.(data);
						} catch {
							// JSON 파싱 실패 시 무시
						}
					}
				}
			}
		}).catch((err) => {
			onError?.(err instanceof Error ? err : new Error(String(err)));
		}).finally(() => {
			invalidateExactScope(scope);
		});
	}
};

/** Bind only this explicit observation context; retain all business defaults and caller options. */
function bindExperienceApi(experience: ExperienceContext | undefined) {
	return {
		get: <T>(path: string, token?: string, projectId?: string, opts?: ApiReadOptions): Promise<T> => api.get<T>(path, token, projectId, { ...opts, experience: opts?.experience ?? experience }),
		post: <T>(path: string, body: unknown, token?: string, projectId?: string, opts?: Parameters<typeof api.post>[4]): Promise<T> => api.post<T>(path, body, token, projectId, { ...opts, experience: opts?.experience ?? experience }),
		put: <T>(path: string, body: unknown, token?: string, projectId?: string, opts?: ApiMutationOptions): Promise<T> => api.put<T>(path, body, token, projectId, { ...opts, experience: opts?.experience ?? experience }),
		patch: <T>(path: string, body: unknown, token?: string, projectId?: string, opts?: ApiMutationOptions): Promise<T> => api.patch<T>(path, body, token, projectId, { ...opts, experience: opts?.experience ?? experience }),
		delete: <T>(path: string, token?: string, projectId?: string, opts?: ApiMutationOptions & { jsonBody?: unknown }): Promise<T> => api.delete<T>(path, token, projectId, { ...opts, experience: opts?.experience ?? experience }),
		upload: <T>(path: string, body: FormData, token?: string, projectId?: string, opts?: { experience?: ExperienceContext; replayOnUnauthorized?: boolean }): Promise<T> => api.upload<T>(path, body, token, projectId, { ...opts, experience: opts?.experience ?? experience }),
		putBlob: <T>(path: string, body: Blob, token?: string, projectId?: string, opts?: ApiMutationOptions): Promise<T> => api.putBlob<T>(path, body, token, projectId, { ...opts, experience: opts?.experience ?? experience }),
		prefetch: (path: string, token?: string, projectId?: string, opts?: PrefetchOptions): Promise<void> => api.prefetch(path, token, projectId, { ...opts, experience: opts?.experience ?? experience }),
		downloadBlob: (path: string, token?: string, projectId?: string, opts?: { experience?: ExperienceContext }): Promise<{ blob: Blob; filename: string }> => api.downloadBlob(path, token, projectId, { ...opts, experience: opts?.experience ?? experience }),
		uploadWithProgress: <T>(path: string, body: FormData, progress: (event: { loaded: number; total: number }) => void, token?: string, projectId?: string, opts?: { experience?: ExperienceContext }): { promise: Promise<T>; abort: () => void } => api.uploadWithProgress<T>(path, body, progress, token, projectId, { ...opts, experience: opts?.experience ?? experience }),
		putWithProgress: <T>(path: string, body: Blob, contentType: string, progress: (event: { loaded: number; total: number }) => void, token?: string, projectId?: string, opts?: { experience?: ExperienceContext }): { promise: Promise<T>; abort: () => void } => api.putWithProgress<T>(path, body, contentType, progress, token, projectId, { ...opts, experience: opts?.experience ?? experience }),
		postSse: <T>(path: string, body: unknown, token?: string, projectId?: string, onMessage?: (data: T) => void, onError?: (error: Error) => void, opts?: { experience?: ExperienceContext }): void => api.postSse<T>(path, body, token, projectId, onMessage, onError, { ...opts, experience: opts?.experience ?? experience }),
		clearPrefetchCache,
	};
}
