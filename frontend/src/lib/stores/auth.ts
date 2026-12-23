import { writable, derived, get } from 'svelte/store';
import { MOCKUP_QUERY_KEY, MOCKUP_STORAGE_KEY, MOCKUP_SESSION_KEY, isMockupProfileId } from '$lib/mockup/contracts';
import type { MockupProfileId } from '$lib/mockup/contracts';
import type { AvailableDomain } from '$lib/types/auth';
import { consumeMappedContinuation, consumeMappedLogin, sessionScopeKey } from '$lib/utils/authSession';

// Ready after authoritative login/refresh mapping or current /auth/me verification.
export const authReady = writable(false);
export const logoutInProgress = writable(false);
// A new tab is recovering the browser session (peer tab or HttpOnly refresh cookie).
export const authRestoring = writable(false);
// Clears project-private views before rescope starts, not after its response arrives.
export const projectSwitching = writable(false);

// Transient verification failure for this token only; never persisted as credentials.
// `failures` counts distinct authentication-service attempts for that token.
export const authRecovery = writable<{ token: string; retryAt: number; failures: number } | null>(null);
/** Consecutive failed attempts after which this device signs out instead of retrying forever. */
export const AUTH_SERVICE_FAILURE_LIMIT = 3;

/**
 * Record one failed authentication-service attempt. Requests failing inside the same
 * cooldown window are one coalesced attempt (refresh plus /me), so they count once.
 * Rate limiting is guidance from a reachable service and does not count as an outage.
 */
export function recordAuthServiceFailure(token: string, retryAt: number, { counted = true }: { counted?: boolean } = {}) {
	authRecovery.update(current => {
		if (current?.token !== token) return { token, retryAt, failures: counted ? 1 : 0 };
		const failures = counted && Date.now() >= current.retryAt ? current.failures + 1 : current.failures;
		return { token, retryAt: Math.max(current.retryAt, retryAt), failures };
	});
}


export interface Project {
	id: string;
	name: string;
	description?: string;
	domain_name?: string | null;
	last_accessed_at?: string | null;
}

export interface AuthState {
	token: string | null;           // access JWT; the refresh JWT is an HttpOnly cookie
	accessExpiresAt: number | null; // access JWT 만료 unix timestamp
	userId: string | null;
	username: string | null;
	projectId: string | null;
	projectName: string | null;
	availableProjects: Project[];
	roles: string[];
	isSystemAdmin: boolean;
	canWrite?: boolean;            // verified capability; role names may be hidden
	federated: boolean;             // login method only, not proof of local password presence
	domainId: string | null;        // explicit working domain, not credential namespace
	domainName: string | null;
	identityDomainId?: string | null; // immutable Keystone credential namespace
	identityDomainName?: string | null;
	availableDomains?: AvailableDomain[];
	canCreateDomain?: boolean;
	isDomainManager: boolean;       // server-verified manager on this domain's Default
	sessionId?: string;             // client-side logical login session; refresh/rescope keep it
}

const initial: AuthState = {
	token: null,
	accessExpiresAt: null,
	userId: null,
	username: null,
	projectId: null,
	projectName: null,
	availableProjects: [],
	roles: [],
	isSystemAdmin: false,
	federated: false,
	domainId: null,
	domainName: null,
	identityDomainId: null,
	identityDomainName: null,
	availableDomains: [],
	canCreateDomain: false,
	isDomainManager: false,
};

export type AuthPersistenceMode = 'real' | 'mock';
type MockupQueryProfile = MockupProfileId | 'off' | 'invalid' | null;

export const AUTH_STORAGE_KEY = 'afterglow_auth';
export const AUTH_LOGOUT_EVENT_KEY = 'afterglow_auth_logout';
const AUTH_LOGOUT_SEEN_KEY = 'afterglow_auth_logout_seen';
const AUTH_CHANNEL = 'afterglow_auth';
// SSR routing hint only (never a credential). It outlives the tab like the refresh cookie;
// Lax so links from other sites still reach the app instead of the login redirect.
const SESSION_MARKER = 'afterglow_session';
const SESSION_MARKER_MAX_AGE = 30 * 24 * 60 * 60;

function readLogoutMarker(): string | null {
	try { return localStorage.getItem(AUTH_LOGOUT_EVENT_KEY); } catch { return null; }
}

function writeSessionMarker(maxAge: number): void {
	const secure = location.protocol === 'https:' ? '; Secure' : '';
	document.cookie = `${SESSION_MARKER}=${maxAge ? '1' : ''}; path=/; SameSite=Lax${secure}; max-age=${maxAge}`;
}

export function clearSessionMarker(): void {
	writeSessionMarker(0);
}

export function hasSessionMarker(): boolean {
	return typeof document !== 'undefined'
		&& document.cookie.split(';').some((cookie) => cookie.trim().startsWith(`${SESSION_MARKER}=1`));
}

function discardLegacyCredentials(): void {
	// Never import browser-wide credentials. Existing sessions must authenticate again.
	try { localStorage.removeItem(AUTH_STORAGE_KEY); } catch { /* storage may be disabled */ }
}

function hasSessionDomain(state: Partial<AuthState>): boolean {
	return typeof state.domainId === 'string' && state.domainId.trim().length > 0;
}

function loadPersistedAuth(): AuthState {
	if (typeof window === 'undefined') return initial;
	try {
		const raw = sessionStorage.getItem(AUTH_STORAGE_KEY);
		if (raw && sessionStorage.getItem(AUTH_LOGOUT_SEEN_KEY) === readLogoutMarker()) {
			const { refreshToken: _legacyRefresh, ...persisted } = JSON.parse(raw) as AuthState & { refreshToken?: unknown };
			const restored = { ...initial, ...persisted } as AuthState;
			// Pre-cutover sessions lack the immutable identity binding; authenticate again.
			if (!restored.token || (hasSessionDomain(restored) && typeof restored.identityDomainId === 'string' && restored.identityDomainId.trim())) {
				return { ...restored, isDomainManager: restored.isDomainManager === true };
			}
		}
		sessionStorage.removeItem(AUTH_STORAGE_KEY);
	} catch { /* unavailable storage means an in-memory session */ }
	return initial;
}

function loadMockAuth(): AuthState {
	if (typeof window === 'undefined') return initial;
	try {
		const raw = sessionStorage.getItem(MOCKUP_STORAGE_KEY);
		if (raw) return { ...initial, ...JSON.parse(raw) };
	} catch {
		/* ignore */
	}
	return initial;
}

function readMockupProfile(): MockupProfileId | null {
	if (typeof window === 'undefined') return null;
	try {
		const raw = sessionStorage.getItem(MOCKUP_SESSION_KEY);
		return isMockupProfileId(raw) ? raw : null;
	} catch {
		return null;
	}
}

function readMockupQuery(): MockupQueryProfile {
	if (typeof window === 'undefined' || typeof window.location?.search !== 'string') return null;
	const params = new URLSearchParams(window.location.search);
	if (!params.has(MOCKUP_QUERY_KEY)) return null;
	const value = params.get(MOCKUP_QUERY_KEY);
	if (value === 'off' || isMockupProfileId(value)) return value;
	return 'invalid';
}

function resolveInitialMockupProfile(): MockupProfileId | null {
	const queryProfile = readMockupQuery();
	if (queryProfile === 'off' || queryProfile === 'invalid') {
		sessionStorage.removeItem(MOCKUP_STORAGE_KEY);
		sessionStorage.removeItem(MOCKUP_SESSION_KEY);
		return null;
	}
	if (queryProfile) {
		if (readMockupProfile() !== queryProfile) {
			sessionStorage.removeItem(MOCKUP_STORAGE_KEY);
		}
		sessionStorage.setItem(MOCKUP_SESSION_KEY, queryProfile);
		return queryProfile;
	}
	return readMockupProfile();
}

export function detectInitialAuthContext(): { mode: AuthPersistenceMode; state: AuthState } {
	if (typeof window !== 'undefined') discardLegacyCredentials();
	if (resolveInitialMockupProfile()) {
		return { mode: 'mock', state: loadMockAuth() };
	}
	return { mode: 'real', state: loadPersistedAuth() };
}

const initialContext = detectInitialAuthContext();
let persistenceMode: AuthPersistenceMode = initialContext.mode;
let mockupProfile: MockupProfileId | null = initialContext.mode === 'mock' ? readMockupProfile() : null;

function readAcknowledgedLogoutMarker(): string | null {
	try { return sessionStorage.getItem(AUTH_LOGOUT_SEEN_KEY); } catch { return null; }
}

// This is the session boundary's acknowledgement, never a routine store update's.
let acknowledgedLogoutMarker = readAcknowledgedLogoutMarker();
function acknowledgeLogoutMarker(marker: string | null): void {
	acknowledgedLogoutMarker = marker;
	try {
		if (marker === null) sessionStorage.removeItem(AUTH_LOGOUT_SEEN_KEY);
		else sessionStorage.setItem(AUTH_LOGOUT_SEEN_KEY, marker);
	} catch { /* retain the acknowledgement for the current in-memory session */ }
}

// Never persisted. The generation also fences same-token/scope A -> B -> A work.
let verificationEpoch = 0;
let verifiedEpoch: number | null = null;
let verificationKey = '';
let pendingVerifiedLogin: AuthState | null = null;
let pendingReadyContinuation: AuthState | null = null;
let pendingVerifiedRefresh: AuthState | null = null;

function invalidateVerification(preserveReadiness = false): void {
	verificationEpoch += 1;
	verifiedEpoch = null;
	if (!preserveReadiness) authReady.set(false);
	authRecovery.set(null);
}

export function getAuthVerificationEpoch(): number {
	return verificationEpoch;
}

export function hasVerifiedAuth(): boolean {
	return persistenceMode === 'real' && verifiedEpoch === verificationEpoch;
}

/** Publish /me metadata only while its exact logical session/token/scope is current. */
export function acceptAuthVerification(epoch: number, verified: Partial<AuthState>): boolean {
	if (epoch !== verificationEpoch || persistenceMode !== 'real' || !get(auth).token) return false;
	verifiedEpoch = epoch;
	auth.update((state) => ({ ...state, ...verified }));
	authRecovery.set(null);
	authReady.set(true);
	return true;
}

export const auth = writable<AuthState>(initialContext.state);
auth.subscribe((state) => {
	const key = JSON.stringify([persistenceMode, state.token, sessionScopeKey(state)]);
	if (key !== verificationKey) {
		verificationKey = key;
		invalidateVerification(state === pendingReadyContinuation);
	}
	if (state === pendingReadyContinuation) pendingReadyContinuation = null;
	if (state === pendingVerifiedLogin || state === pendingVerifiedRefresh) {
		pendingVerifiedLogin = null;
		pendingVerifiedRefresh = null;
		verifiedEpoch = verificationEpoch;
		authReady.set(true);
	}
});
if (initialContext.mode === 'mock' && initialContext.state.token) {
	authReady.set(true);
}

// Every tab follows one browser session: the HttpOnly refresh cookie is shared, so a
// rotation in any tab retires the others' access tokens unless they adopt the result.
let channel: BroadcastChannel | null = null;
let adoptingShared = false;
let publishedToken: string | null = null;

// `logout` is the sender's acknowledged logout generation; state from before the
// latest explicit logout is never adopted, whichever event arrives first.
type SharedAuthMessage = { type: 'request' } | { type: 'state'; state: AuthState; logout: string | null };

function publishSharedAuth(state: AuthState): void {
	if (!channel || !state.token) return;
	writeSessionMarker(SESSION_MARKER_MAX_AGE);
	publishedToken = state.token;
	channel.postMessage({ type: 'state', state, logout: acknowledgedLogoutMarker } satisfies SharedAuthMessage);
}

/** Adopt a peer tab's newer access token (rotation, rescope, or a new login). */
function adoptSharedAuth(state: AuthState, logout: string | null): void {
	const current = get(auth);
	if (persistenceMode !== 'real' || get(logoutInProgress) || !state?.token || state.token === current.token) return;
	if (logout !== readLogoutMarker()) return;
	// A reloaded tab may still hold a retired token; only an equal-or-later issue wins.
	if (current.token && (state.accessExpiresAt ?? 0) < (current.accessExpiresAt ?? 0)) return;
	if (!hasSessionDomain(state) || typeof state.identityDomainId !== 'string' || !state.identityDomainId.trim()) return;
	acknowledgeLogoutMarker(logout);
	pendingVerifiedLogin = null;
	pendingReadyContinuation = null;
	pendingVerifiedRefresh = null;
	publishedToken = state.token;
	adoptingShared = true;
	try {
		auth.set({ ...initial, ...state, isDomainManager: state.isDomainManager === true });
	} finally {
		adoptingShared = false;
	}
}

/** Ask open tabs for the current session; resolves true once this tab holds a token. */
export function requestSharedAuth(timeoutMs: number): Promise<boolean> {
	if (get(auth).token) return Promise.resolve(true);
	if (!channel) return Promise.resolve(false);
	const { promise, resolve } = Promise.withResolvers<boolean>();
	let settled = false;
	let stop: (() => void) | undefined;
	const finish = (value: boolean) => {
		if (settled) return;
		settled = true;
		clearTimeout(timer);
		stop?.();
		resolve(value);
	};
	const timer = setTimeout(() => finish(!!get(auth).token), timeoutMs);
	stop = auth.subscribe((state) => { if (state.token) finish(true); });
	if (settled) stop();
	else channel.postMessage({ type: 'request' } satisfies SharedAuthMessage);
	return promise;
}

// Credentials survive reloads in this tab; peers receive access tokens only over a same-origin channel.
if (typeof window !== 'undefined') {
	if (typeof BroadcastChannel !== 'undefined') {
		channel = new BroadcastChannel(AUTH_CHANNEL);
		(channel as BroadcastChannel & { unref?: () => void }).unref?.();
		channel.onmessage = (event: MessageEvent<SharedAuthMessage>) => {
			const message = event.data;
			if (persistenceMode !== 'real' || !message) return;
			if (message.type === 'request') publishSharedAuth(get(auth));
			else if (message.type === 'state') adoptSharedAuth(message.state, message.logout ?? null);
		};
	}
	// A restored (possibly retired) token is never announced; only later issues are.
	publishedToken = get(auth).token;

	auth.subscribe(($auth) => {
		const key = persistenceMode === 'mock' ? MOCKUP_STORAGE_KEY : AUTH_STORAGE_KEY;
		try {
			if ($auth.token) {
				sessionStorage.setItem(key, JSON.stringify($auth));
			} else {
				sessionStorage.removeItem(key);
			}
		} catch { /* keep the current in-memory session if storage is unavailable */ }
		if (persistenceMode === 'mock' || !$auth.token) return;
		// A newly opened logged-out tab must not delete another tab's SSR marker.
		writeSessionMarker(SESSION_MARKER_MAX_AGE);
		if (!adoptingShared && $auth.token !== publishedToken) publishSharedAuth($auth);
	});

	const renewSessionMarker = () => {
		if (persistenceMode === 'real' && get(auth).token && !get(logoutInProgress)) {
			writeSessionMarker(SESSION_MARKER_MAX_AGE);
		}
	};
	window.addEventListener?.('focus', renewSessionMarker);
	globalThis.document?.addEventListener?.('visibilitychange', () => {
		if (document.visibilityState === 'visible') renewSessionMarker();
	});

	// Explicit logout is also announced through a secret-free storage marker.
	window.addEventListener?.('storage', (e: StorageEvent) => {
		if (e.storageArea && e.storageArea !== localStorage) return;
		if (e.key !== AUTH_LOGOUT_EVENT_KEY || !e.newValue) return;
		// Events are queued. An older event must not revoke a new login that
		// already acknowledged a later marker, and refresh cannot acknowledge either.
		const latestMarker = readLogoutMarker();
		if (latestMarker !== null && e.newValue !== latestMarker) return;
		if (acknowledgedLogoutMarker === e.newValue) return;
		acknowledgeLogoutMarker(e.newValue);
		try { sessionStorage.removeItem(AUTH_STORAGE_KEY); } catch { /* clear memory below */ }
		if (persistenceMode === 'mock') return;
		clearSessionMarker();
		authReady.set(false);
		auth.set(initial);
	});
	if (persistenceMode === 'real' && channel) channel.postMessage({ type: 'request' } satisfies SharedAuthMessage);
}

export function enterMockAuth(snapshot: AuthState, profile?: MockupProfileId): void {
	invalidateVerification();
	persistenceMode = 'mock';
	mockupProfile = profile ?? mockupProfile;
	if (mockupProfile && typeof sessionStorage !== 'undefined') {
		sessionStorage.setItem(MOCKUP_SESSION_KEY, mockupProfile);
	}
	auth.set(snapshot);
	authReady.set(true);
}

export function exitMockAuth(): void {
	invalidateVerification();
	if (typeof localStorage !== 'undefined') {
		// Clean a legacy cross-tab snapshot left by older mockup builds.
		localStorage.removeItem(MOCKUP_STORAGE_KEY);
	}
	if (typeof sessionStorage !== 'undefined') {
		sessionStorage.removeItem(MOCKUP_STORAGE_KEY);
		sessionStorage.removeItem(MOCKUP_SESSION_KEY);
	}
	mockupProfile = null;
	persistenceMode = 'real';
	auth.set(loadPersistedAuth());
	authReady.set(false);
}

export function isMockAuthActive(): boolean {
	return persistenceMode === 'mock';
}

export function getMockupProfile(): MockupProfileId | null {
	return mockupProfile;
}

export const isLoggedIn = derived(auth, ($auth) => $auth.token !== null);
export const isAdmin = derived(auth, ($auth) => $auth.isSystemAdmin === true);
// Display gate only: the IAM API re-validates domain-manager authority on every request.
export const canManageDomain = derived(
	auth,
	($auth) => $auth.isDomainManager === true && hasSessionDomain($auth),
);
export const canWrite = derived(
	auth,
	($auth) =>
		$auth.isSystemAdmin === true ||
		// Mirrors backend PROJECT_WRITE_ROLE_NAMES (reader/member boundary; manager is domain administration).
		($auth.canWrite ?? $auth.roles.some((r) => ['admin', 'member'].includes(r.toLowerCase())))
);
export const isReader = derived(
	[auth, canWrite],
	([$auth, $canWrite]) => !$canWrite && $auth.roles.some((r) => r.toLowerCase() === 'reader')
);

// Use only after password/OIDC authentication succeeds, not for refresh/rescope.
// Each login starts a new logical session; refresh and rescope keep its sessionId.
export function setLoginAuth(data: Partial<AuthState> & { token: string }): void {
	if (persistenceMode === 'real' && typeof window !== 'undefined') {
		acknowledgeLogoutMarker(readLogoutMarker());
	}
	invalidateVerification();
	const mapped = consumeMappedLogin(data);
	const state = { ...initial, ...data, sessionId: crypto.randomUUID() };
	pendingVerifiedLogin = mapped && persistenceMode === 'real' ? state : null;
	auth.set(state);
}

export function setAuth(data: Partial<AuthState> & { token: string }) {
	const previous = get(auth);
	const continuation = consumeMappedContinuation(data, previous);
	const verifiedRefresh = continuation === 'refresh' && hasVerifiedAuth();
	const state = { ...previous, ...data };
	// Preserve established views through native continuation; only an exact,
	// complete refresh of an already verified generation also replaces /me proof.
	pendingReadyContinuation = continuation && persistenceMode === 'real' && get(authReady)
		&& !!previous.token && !!data.token ? state : null;
	invalidateVerification(pendingReadyContinuation !== null);
	pendingVerifiedRefresh = verifiedRefresh && pendingReadyContinuation !== null ? state : null;
	auth.set(state);
}

export function setProject(projectId: string, projectName: string) {
	auth.update((state) => ({
		...state,
		projectId,
		projectName
	}));
}

export function setAvailableProjects(projects: Project[]) {
	auth.update((state) => ({
		...state,
		availableProjects: projects
	}));
}

let rejectedSessions = 0;

/** Counts sessions the server rejected, which unlike an explicit logout express no user intent. */
export function getRejectedSessionCount(): number {
	return rejectedSessions;
}

/** Explicit logout/revocation broadcasts; automatic credential rejection clears only this tab. */
export function clearAuth({ broadcast = true }: { broadcast?: boolean } = {}) {
	pendingVerifiedLogin = null;
	pendingReadyContinuation = null;
	pendingVerifiedRefresh = null;
	if (!broadcast && get(auth).token) rejectedSessions += 1;
	invalidateVerification();
	if (broadcast && persistenceMode === 'real' && typeof window !== 'undefined' && get(auth).token) {
		try {
			// Random event id only: no identity, access token or refresh token.
			const marker = crypto.randomUUID();
			localStorage.setItem(AUTH_LOGOUT_EVENT_KEY, marker);
			acknowledgeLogoutMarker(marker);
		} catch { /* local logout still succeeds when storage is unavailable */ }
		clearSessionMarker();
	}
	authReady.set(false);
	auth.set(initial);
}

